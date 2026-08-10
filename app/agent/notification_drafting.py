"""
Drafts one Slack message PER DEPARTMENT for a single asset event -- same
tone-appropriate-per-audience idea the user asked for: Engineering gets the
technical failing-check payload and any prior incident on record; Marketing
and Sales (declared "interested consumers" of the asset, not owners) get a
plain-English, reassurance-toned message with no technical detail.

Single structured-output LLM call (Qwen), same pattern as
app/agent/rule_drafting.py's draft_rule() -- not a tool-using agent, no
DataHub investigation, just grounded generation over data the caller
already fetched. This module ONLY ever produces message text. It has no
DataHub write path and calls no Slack API itself -- the caller
(app/api/routes/governance.py's notify-departments route) is the only
place these messages are ever actually sent, and only after a human
explicitly triggers it. Same "agents recommend/draft, a human action
triggers the send" boundary as everywhere else in this codebase; there is
no path from this module to resolving, flagging, or fixing anything.
"""
import asyncio
import json

from anthropic import AsyncAnthropic

from app.config import QWEN_API_KEY, QWEN_BASE_URL, QWEN_MODEL

SYSTEM_PROMPT = """You draft short Slack messages announcing a data quality issue,
one per department, each tailored to that department's relationship to the data.

You are given: the asset's name, its current trust score and verdict, whether it
holds PII, the failing check's description and native result values (if any), a
prior similar incident's summary (if any), and the list of departments to draft
for. Departments fall into two roles you must write differently:

- The department that OWNS the asset (matches its DataHub domain) gets a
  TECHNICAL message: name the exact failing check and the bad value(s) seen,
  mention the prior incident if one is given (how it was resolved before), and
  note explicitly if the asset holds PII.
- Every other department is a DOWNSTREAM CONSUMER, not an owner. Their message
  is PLAIN-ENGLISH, reassurance-toned, no column names, no numbers, no technical
  detail: something like "we found a data issue affecting <asset>, the data team
  is on it, more info if needed." If the asset holds PII, still note that plainly
  in non-technical language (e.g. "this data includes personal information").

Respond with ONLY a JSON object, no other text, no markdown fences, shaped exactly:
{"<department name>": "<message text>", ...} -- one key per department given,
in the same casing they were given in."""


async def draft_department_messages(
    *,
    asset_name: str,
    asset_urn: str,
    score: int,
    verdict: str,
    is_pii: bool,
    failing_rule: dict | None,
    prior_incident: dict | None,
    departments: list[str],
    owning_department: str | None,
) -> dict[str, str]:
    client = AsyncAnthropic(api_key=QWEN_API_KEY, base_url=QWEN_BASE_URL)
    user_message = (
        f"Asset: {asset_name} ({asset_urn})\n"
        f"Score: {score} — {verdict}\n"
        f"Holds PII: {is_pii}\n"
        f"Owning department: {owning_department or 'unknown'}\n"
        f"Failing check: {json.dumps(failing_rule) if failing_rule else 'none currently failing'}\n"
        f"Prior similar incident: {json.dumps(prior_incident) if prior_incident else 'none on record'}\n"
        f"Departments to draft for: {json.dumps(departments)}"
    )
    response = await client.messages.create(
        model=QWEN_MODEL,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    text = "".join(block.text for block in response.content if block.type == "text")

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1:
            parsed = {}
        else:
            try:
                parsed = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                parsed = {}

    # Never let a malformed/unavailable LLM response block the notify
    # action -- fall back to a fixed deterministic message per department,
    # same graceful-degrade posture as app/integrations/slack.py's
    # is_configured() check.
    return {dept: parsed.get(dept) or _fallback_message(dept, asset_name, score, verdict, is_pii, owning_department) for dept in departments}


def _fallback_message(department: str, asset_name: str, score: int, verdict: str, is_pii: bool, owning_department: str | None) -> str:
    pii_note = " This asset holds PII." if is_pii else ""
    if department == owning_department:
        return f"{asset_name} is scoring {score} ({verdict}).{pii_note} Check it in DataHub."
    return f"Heads up — a data issue was found affecting {asset_name}. The data team is on it.{pii_note}"


def draft_department_messages_sync(**kwargs) -> dict[str, str]:
    return asyncio.run(draft_department_messages(**kwargs))


OWNER_ALERT_SYSTEM_PROMPT = """You draft a short Slack message alerting an asset's
owner to a data quality problem. You are given the asset's name, its current trust
score and verdict, whether it holds PII, the failing check's description and native
result values (if any), which upstream asset (if any) is the actual root cause of
the score drop, and a prior similar incident's summary (if any).

Write ONE specific, technical sentence or two explaining WHAT actually broke and
WHERE -- not a restatement of the score. If a failing check is given, name it and
the bad value(s) seen. If a root cause asset is given and it's different from this
asset, say the problem originates there, not here. If a prior incident is given,
mention it briefly (e.g. "same failure as before, resolved by X"). If the asset
holds PII, say so explicitly. If nothing is currently failing (score dropped for a
hygiene reason -- staleness, an unowned asset, schema churn), say that plainly
instead of inventing a check that doesn't exist.

Respond with ONLY a JSON object, no other text, no markdown fences, shaped exactly:
{"message": "<the message text>"}"""


async def draft_owner_alert(
    *,
    asset_name: str,
    asset_urn: str,
    score: int,
    verdict: str,
    is_pii: bool,
    failing_rule: dict | None,
    root_cause_name: str | None,
    prior_incident: dict | None,
) -> str:
    client = AsyncAnthropic(api_key=QWEN_API_KEY, base_url=QWEN_BASE_URL)
    user_message = (
        f"Asset: {asset_name} ({asset_urn})\n"
        f"Score: {score} — {verdict}\n"
        f"Holds PII: {is_pii}\n"
        f"Failing check: {json.dumps(failing_rule) if failing_rule else 'none currently failing'}\n"
        f"Root cause asset (if different from this one): {root_cause_name or 'this asset itself'}\n"
        f"Prior similar incident: {json.dumps(prior_incident) if prior_incident else 'none on record'}"
    )
    response = await client.messages.create(
        model=QWEN_MODEL,
        max_tokens=512,
        system=OWNER_ALERT_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    text = "".join(block.text for block in response.content if block.type == "text")

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        parsed = {}
        if start != -1 and end != -1:
            try:
                parsed = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass

    message = parsed.get("message")
    if message:
        return message

    # Fallback -- never block the alert over a malformed/unavailable LLM response.
    pii_note = " This asset holds PII." if is_pii else ""
    if failing_rule:
        return f"{asset_name} is failing a check: {failing_rule.get('description', 'unspecified rule')}.{pii_note}"
    if root_cause_name and root_cause_name != asset_name:
        return f"{asset_name} is scoring {score} ({verdict}) — capped by an upstream issue in {root_cause_name}.{pii_note}"
    return f"{asset_name} is scoring {score} ({verdict}).{pii_note}"


def draft_owner_alert_sync(**kwargs) -> str:
    return asyncio.run(draft_owner_alert(**kwargs))
