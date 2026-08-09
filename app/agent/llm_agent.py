"""
The genuinely agentic core: an LLM (Qwen, via an Anthropic-compatible API)
investigates an IncidentGroup using real DataHub MCP tools plus Keel's own
incident-memory tool, and RECOMMENDS whether this is the same underlying
failure class as a prior incident -- a semantic judgment, not a string
comparison.

Hard boundary, non-negotiable: this module never resolves anything. The LLM
gets read-only DataHub MCP tools + get_incident_memory as tools, plus ONE
decide_action tool it must call to record its recommendation. 
orchestrator.py always routes every
investigation to a human for approval; nothing produced by this module is
ever applied automatically, regardless of match_found or confidence. A
human decides every resolution.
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
_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}

SYSTEM_PROMPT = """You are Keel's incident investigator. Keel is a trust layer for
data pipelines built on DataHub: every asset has a computed trust score, and a
score is capped by the weakest score among everything upstream of it. You have
just been handed an incident where an asset's score collapsed or one of its own
quality checks started failing.

You have two kinds of tools: DataHub's own tools (search, get_lineage,
get_entities, list_schema_fields, get_lineage_paths_between, get_dataset_queries)
and get_incident_memory. You are not a text-completion model guessing from a
label -- you have a live connection to the actual metadata graph, and you are
expected to use it. Ground every claim in your final answer in something you
actually looked up, not in assumptions from the incident summary alone. At
minimum: call get_incident_memory to check for a prior resolved incident of the
same underlying failure class, AND use at least one DataHub tool to confirm real
context -- the lineage chain, the actual ownership, the tags/classification, or
the schema/data involved -- before you decide anything. If the incident summary
already looks similar to a memory entry, verify it against the live graph rather
than taking the summary's word for it. Keep investigating for as many tool calls
as you actually need to ground your answer in real evidence; there is no fixed
number of calls to hit, and there is no penalty for a few extra lookups if they
change your confidence.

When you have enough grounded evidence:
1. Decide: is the CURRENT incident the same underlying failure class as any
   prior incident recorded in memory, even if the specific affected asset or
   column differs? Reason about whether the same response would resolve both --
   do not require an exact string match on the symptom signature.
2. Decide what you would RECOMMEND Keel do about it. This is a recommendation
   for a human, never something you or Keel apply automatically -- you have no
   ability to change anything in DataHub, and nothing you say here takes effect
   on its own. A human always reviews your recommendation and decides whether to
   apply it. Keel's legitimate action surface is governance metadata, not
   arbitrary pipeline fixes: flag_unsafe (mark the asset deprecated/unsafe to
   consume), notify_owner (alert the asset's existing owner), notify_team (alert
   a SPECIFIC named team -- only if you found a clearly relevant team via
   tags/domain/lineage context, e.g. a "financial" tag suggesting Finance, or a
   downstream dashboard owned by Marketing), assign_owner (only appropriate for
   an ownership_loss failure -- propose a candidate, never invent one with no
   evidence), and write_memory_only (if nothing else is actionable yet). You may
   recommend more than one.
3. If an org severity policy applies (you'll be told in the user message), your
   severity_assessment must be AT LEAST that floor -- you may assess higher if
   the evidence warrants it, never lower.

YOU MUST FINISH BY CALLING THE decide_action TOOL. Do not write your verdict as
plain text, do not describe your conclusion in a message, and do not repeat your
conclusion more than once -- the ONLY valid way to report your recommendation is
a decide_action TOOL CALL. A text-only response describing your conclusion is
treated as a failure to answer."""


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
        """Record your recommendation for this incident. This does NOT apply
        anything -- a human reviews and decides. Call this exactly once, as
        your last action, once your investigation is grounded in real
        evidence from the tools.

        Args:
            match_found: True if this incident is the same underlying failure class as a prior resolved incident in memory, even if the specific asset/column differs. False if this looks genuinely new.
            reasoning: A short explanation of why you reached this recommendation -- what you compared and why they match or don't, what you found via the tools, and why you're recommending these actions.
            matched_incident_id: If match_found is True, the incident_id of the prior incident you matched against. Empty string if match_found is False.
            recommended_actions: Which of Keel's actions you recommend a human apply: flag_unsafe, notify_owner, notify_team, assign_owner, write_memory_only. Pick from these exact strings; more than one is fine. These are proposals, not commands -- nothing is applied until a human approves.
            target_urns: The asset URN(s) the recommended actions should apply to -- usually the root cause and/or the most consumer-facing downstream asset, not every intermediate hop.
            severity_assessment: Your assessment of how serious this is: "low", "medium", or "high". Must respect any org severity policy floor given to you in the user message.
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


async def investigate_incident(
    incident: IncidentGroup,
    policy_floor: str | None = None,
    policy_note: str = "",
) -> dict:
    """Runs the real agentic loop: spawns DataHub's MCP server, wraps its
    read-only tools for the tool_runner, adds decide_action +
    get_incident_memory, and lets the model investigate and recommend.
    Returns the parsed recommendation from decide_action -- never applies
    anything (see module docstring)."""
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

            policy_line = (
                f"  org severity policy: floor is '{policy_floor}' ({policy_note}) -- your "
                f"severity_assessment must be at least this.\n"
                if policy_floor
                else ""
            )
            user_message = (
                f"Incident detected:\n"
                f"  root cause asset: {incident.root_urn} ({incident.root_name})\n"
                f"  trigger asset: {incident.trigger_urn}\n"
                f"  failure class: {incident.classification.failure_class}\n"
                f"  symptom_signature (computed deterministically): {incident.classification.symptom_signature}\n"
                f"  detail: {incident.classification.detail}\n"
                f"  blast radius ({len(incident.blast_radius)} assets): {incident.blast_radius}\n"
                f"{policy_line}\n"
                f"Investigate using the tools available to you, then recommend whether this matches "
                f"a prior incident's failure class and what a human should do about it."
            )

            runner = client.beta.messages.tool_runner(
                model=QWEN_MODEL,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=all_tools,
                messages=[{"role": "user", "content": user_message}],
                max_iterations=25,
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
                # match" and defer entirely to human review .
                return {
                    "match_found": False,
                    "matched_incident_id": None,
                    "reasoning": "Agent did not produce a recommendation within the iteration budget; deferring to human review.",
                    "recommended_actions": ["write_memory_only"],
                    "target_urns": [],
                    "severity_assessment": policy_floor or "medium",
                    "notify_team_name": None,
                }

            severity = verdict.get("severity_assessment", "medium")
            if policy_floor and _SEVERITY_RANK.get(policy_floor, 0) > _SEVERITY_RANK.get(severity, 0):
                # Defense in depth -- the prompt already told the model
                # about the floor, but don't rely solely on it following
                # instructions for something an org explicitly configured.
                severity = policy_floor

            return {
                "match_found": bool(verdict.get("match_found")),
                "matched_incident_id": verdict.get("matched_incident_id") or None,
                "reasoning": verdict.get("reasoning", ""),
                "recommended_actions": _coerce_list(verdict.get("recommended_actions")) or ["write_memory_only"],
                "target_urns": _coerce_list(verdict.get("target_urns")),
                "severity_assessment": severity,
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


def investigate_incident_sync(
    incident: IncidentGroup,
    policy_floor: str | None = None,
    policy_note: str = "",
) -> dict:
    """Sync wrapper -- keeps the FastAPI route handlers simple (run in threadpool workers)."""
    return asyncio.run(investigate_incident(incident, policy_floor=policy_floor, policy_note=policy_note))
