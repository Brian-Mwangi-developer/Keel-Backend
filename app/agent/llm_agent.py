"""
The genuinely agentic core: an LLM (Qwen, via an Anthropic-compatible API)
investigates an IncidentGroup using real DataHub MCP tools plus Keel's own
incident-memory tool, and decides whether this is the same underlying
failure class as a prior incident -- a semantic judgment, not a string
comparison.

Tool boundary (deliberate, mirrors the proven reference agent exactly): the
LLM gets read-only DataHub MCP tools + get_incident_memory as tools, plus
ONE decide_action tool it must call to commit its verdict. Actually applying
any action and writing memory happen as deterministic Python in
orchestrator.py/actions.py, called AFTER this function returns -- an LLM's
tool call should not be the thing that directly mutates DataHub or notifies
a team with no checkpoint in between.
"""
import asyncio
import json

from anthropic import AsyncAnthropic, beta_async_tool
from anthropic.lib.tools.mcp import async_mcp_tool
from mcp import ClientSession
from mcp.client.stdio import stdio_client

from app.agent.classify import IncidentGroup
from app.agent.mcp_tools import READ_ONLY_TOOL_NAMES, call_get_incident_memory, mcp_server_params
from app.config import QWEN_API_KEY, QWEN_BASE_URL, QWEN_MODEL

RECOMMENDED_ACTION_CHOICES = ["flag_unsafe", "notify_owner", "notify_team", "assign_owner", "write_memory_only"]

SYSTEM_PROMPT = """You are Keel's incident investigator. Keel is a trust layer for
data pipelines built on DataHub: every asset has a computed trust score, and a
score is capped by the weakest score among everything upstream of it. You have
just been handed an incident where an asset's score collapsed or one of its own
quality checks started failing.

Your job, in order:
1. Call get_incident_memory to read this root-cause asset's stored history of
   prior incidents and how each was resolved. Do this first -- it's usually
   enough on its own.
2. Optionally use the DataHub tools (search, get_lineage, get_entities,
   list_schema_fields, etc.) for extra context -- confirm the lineage chain,
   check ownership, check tags/classification. Skip this if incident memory
   already gives you enough to decide.
3. Decide: is the CURRENT incident the same underlying failure class as any
   prior incident recorded in memory, even if the specific affected asset or
   column differs? Reason about whether the same response would resolve both --
   do not require an exact string match on the symptom signature.
4. Decide what Keel should DO about it. Keel's legitimate action surface is
   governance metadata, not arbitrary pipeline fixes: flag_unsafe (mark the
   asset deprecated/unsafe to consume), notify_owner (alert the asset's
   existing owner), notify_team (alert a SPECIFIC named team -- use this only
   if you found a clearly relevant team via tags/domain/lineage context, e.g.
   a "financial" tag suggesting Finance, or a downstream dashboard owned by
   Marketing), assign_owner (only appropriate for an ownership_loss failure --
   propose a candidate owner, never invent one with no evidence), and
   write_memory_only (if nothing else is actionable yet). You may recommend
   more than one.

YOU MUST FINISH BY CALLING THE decide_action TOOL. Do not write your verdict as
plain text, do not describe your conclusion in a message, and do not repeat
your conclusion more than once -- the ONLY valid way to report your decision is
a decide_action TOOL CALL. A text-only response describing your conclusion is
treated as a failure to answer. Call decide_action within your first 4 tool
calls -- you usually have enough information after reading incident memory and
at most one or two DataHub lookups."""


def _decide_action_tool():
    @beta_async_tool
    async def decide_action(
        match_found: bool,
        reasoning: str,
        matched_incident_id: str = "",
        recommended_actions: list[str] | None = None,
        target_urns: list[str] | None = None,
        severity_assessment: str = "medium",
        notify_team_name: str = "",
    ) -> str:
        """Commit your final verdict on this incident. Call this exactly once, as your last action.

        Args:
            match_found: True if this incident is the same underlying failure class as a prior resolved incident in memory, even if the specific asset/column differs. False if this looks genuinely new.
            reasoning: A short explanation of why you reached this verdict -- what you compared and why they match or don't, and why you chose the recommended actions.
            matched_incident_id: If match_found is True, the incident_id of the prior incident you matched against. Empty string if match_found is False.
            recommended_actions: Which of Keel's actions to take: flag_unsafe, notify_owner, notify_team, assign_owner, write_memory_only. Pick from these exact strings; more than one is fine.
            target_urns: The asset URN(s) the recommended actions should apply to -- usually the root cause and/or the most consumer-facing downstream asset, not every intermediate hop.
            severity_assessment: Your assessment of how serious this is: "low", "medium", or "high".
            notify_team_name: If you recommended notify_team, name the specific team (e.g. "Marketing", "Finance") -- infer it from tags/domain/lineage context (e.g. a "financial" tag or a downstream dashboard's owning group), never invent one with no evidence. Empty string if notify_team wasn't recommended.
        """
        return json.dumps(
            {
                "match_found": match_found,
                "reasoning": reasoning,
                "matched_incident_id": matched_incident_id or None,
                "recommended_actions": recommended_actions or ["write_memory_only"],
                "target_urns": target_urns or [],
                "severity_assessment": severity_assessment,
                "notify_team_name": notify_team_name or None,
            }
        )

    return decide_action


def _get_incident_memory_tool(root_urn: str):
    @beta_async_tool
    async def get_incident_memory() -> str:
        """Read the stored incident-memory patterns for this dataset -- prior
        incidents and how each was resolved (symptom_signature, failure_class,
        recommended_actions, resolved_by, resolved_at)."""
        return call_get_incident_memory(root_urn)

    return get_incident_memory


async def investigate_incident(incident: IncidentGroup) -> dict:
    """Runs the real agentic loop: spawns DataHub's MCP server, wraps its
    read-only tools for the tool_runner, adds decide_action +
    get_incident_memory, and lets the model investigate and decide. Returns
    the parsed verdict from decide_action."""
    client = AsyncAnthropic(api_key=QWEN_API_KEY, base_url=QWEN_BASE_URL)

    async with stdio_client(mcp_server_params()) as (read, write):
        async with ClientSession(read, write) as mcp_session:
            await mcp_session.initialize()
            mcp_tools_result = await mcp_session.list_tools()

            datahub_tools = [
                async_mcp_tool(t, mcp_session)
                for t in mcp_tools_result.tools
                if t.name in READ_ONLY_TOOL_NAMES
            ]
            all_tools = datahub_tools + [_get_incident_memory_tool(incident.root_urn), _decide_action_tool()]

            user_message = (
                f"Incident detected:\n"
                f"  root cause asset: {incident.root_urn} ({incident.root_name})\n"
                f"  trigger asset: {incident.trigger_urn}\n"
                f"  failure class: {incident.classification.failure_class}\n"
                f"  symptom_signature (computed deterministically): {incident.classification.symptom_signature}\n"
                f"  detail: {incident.classification.detail}\n"
                f"  blast radius ({len(incident.blast_radius)} assets): {incident.blast_radius}\n\n"
                f"Investigate and decide whether this matches a prior incident's failure class, "
                f"and what Keel should do about it."
            )

            runner = client.beta.messages.tool_runner(
                model=QWEN_MODEL,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=all_tools,
                messages=[{"role": "user", "content": user_message}],
                max_iterations=8,  # defense in depth against a model that never calls decide_action
            )

            verdict = None
            async for message in runner:
                for block in message.content:
                    if block.type == "tool_use" and block.name == "decide_action":
                        verdict = block.input
                if verdict is not None:
                    break

            if verdict is None:
                # Model never called decide_action -- fail safe to "no
                # match", which routes to human approval rather than
                # silently auto-resolving on an unclear signal.
                return {
                    "match_found": False,
                    "matched_incident_id": None,
                    "reasoning": "Agent did not produce a decision within the iteration budget; failing safe to human review.",
                    "recommended_actions": ["write_memory_only"],
                    "target_urns": [],
                    "severity_assessment": "medium",
                    "notify_team_name": None,
                }

            return {
                "match_found": bool(verdict.get("match_found")),
                "matched_incident_id": verdict.get("matched_incident_id") or None,
                "reasoning": verdict.get("reasoning", ""),
                "recommended_actions": _coerce_list(verdict.get("recommended_actions")) or ["write_memory_only"],
                "target_urns": _coerce_list(verdict.get("target_urns")),
                "severity_assessment": verdict.get("severity_assessment", "medium"),
                "notify_team_name": verdict.get("notify_team_name") or None,
            }


def _coerce_list(value) -> list[str]:
    """Qwen (via this Anthropic-compatible endpoint) sometimes serializes
    array-typed tool arguments as a JSON-encoded STRING instead of a native
    array -- observed live, not hypothetical (recommended_actions came back
    as '[\"notify_owner\", \"flag_unsafe\"]', a string, not a list). Accept
    both rather than let a formatting quirk downstream of the model's
    control break the action pipeline."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else [value]
        except json.JSONDecodeError:
            return [value]
    return []


def investigate_incident_sync(incident: IncidentGroup) -> dict:
    """Sync wrapper -- keeps the FastAPI route handlers simple (they run in
    threadpool workers, same as everywhere else in this codebase)."""
    return asyncio.run(investigate_incident(incident))
