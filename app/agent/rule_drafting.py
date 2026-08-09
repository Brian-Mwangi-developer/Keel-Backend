"""
Turns a natural-language quality-rule description into a structured draft
Keel's existing rules API can create -- e.g. "demand_index should never go
above 1" -> {column: "demand_index", operator: "less_than_or_equal_to",
value: "1", severity: "warning"}.

A single structured-output LLM call (Qwen), not a tool-using agent: it
needs the target asset's REAL schema as grounding context so it never
references a column that doesn't exist, not live DataHub investigation.

Consistent with "agents recommend, humans decide" (see
app/agent/orchestrator.py): this returns a DRAFT only. It never calls
create_or_update_rule itself -- the caller (a human, via the UI) reviews,
edits if needed, and submits it through the existing POST /rules endpoint
themselves.
"""
import asyncio
import json

from anthropic import AsyncAnthropic

from app.config import QWEN_API_KEY, QWEN_BASE_URL, QWEN_MODEL
from app.datahub.client import get_sdk_client

SYSTEM_PROMPT = """You translate a plain-language data quality rule description
into a structured rule Keel can register as a DataHub assertion. You are given
the target asset's REAL schema fields -- only ever reference a column that
actually exists in that list; if the description doesn't clearly map to one of
them, set "column" to null and explain the mismatch in "description" instead of
guessing. Respond with ONLY a JSON object, no other text, no markdown fences,
shaped exactly:
{
  "column": "<schema field name, or null for a table-level/row-count rule>",
  "operator": "between" | "greater_than" | "greater_than_or_equal_to" | "less_than" | "less_than_or_equal_to" | "equal_to" | "not_equal_to" | "not_null",
  "value": "<string, for single-value operators, else null>",
  "min_value": "<string, for between, else null>",
  "max_value": "<string, for between, else null>",
  "severity": "critical" | "warning",
  "description": "<a short human-readable restatement of the rule>"
}
Infer severity from the language used -- "must never", "critical", "always",
"cannot" imply critical; softer language ("should", "ideally") implies warning.
Default to "warning" if genuinely ambiguous."""


def _get_schema_fields(asset_urn: str) -> list[dict]:
    client = get_sdk_client()
    entity = client.entities.get(asset_urn)
    fields = getattr(entity, "schema", None) or []
    return [{"path": f.field_path, "type": f.native_type} for f in fields]


async def draft_rule(asset_urn: str, description_text: str) -> dict:
    fields = _get_schema_fields(asset_urn)

    client = AsyncAnthropic(api_key=QWEN_API_KEY, base_url=QWEN_BASE_URL)
    user_message = (
        f"Asset: {asset_urn}\n"
        f"Schema fields: {json.dumps(fields)}\n\n"
        f"Rule description: {description_text}"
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
        # Tolerate a model that wraps the JSON in prose or fences despite
        # instructions not to -- extract the outermost object rather than
        # fail the whole draft over formatting.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1:
            raise ValueError(f"Model did not return parseable JSON: {text[:500]!r}")
        parsed = json.loads(text[start : end + 1])

    return {
        "asset_urn": asset_urn,
        "column": parsed.get("column"),
        "operator": parsed.get("operator"),
        "value": parsed.get("value"),
        "min_value": parsed.get("min_value"),
        "max_value": parsed.get("max_value"),
        "severity": parsed.get("severity", "warning"),
        "description": parsed.get("description", description_text),
        "available_fields": [f["path"] for f in fields],
    }


def draft_rule_sync(asset_urn: str, description_text: str) -> dict:
    return asyncio.run(draft_rule(asset_urn, description_text))
