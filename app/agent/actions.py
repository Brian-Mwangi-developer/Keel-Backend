"""
Deterministic action registry -- the ONLY code path that mutates DataHub
state or sends a notification as a result of an incident. The LLM in
llm_agent.py only ever RECOMMENDS action names; this module applies them --
and it is only ever called from app/agent/orchestrator.py's
resolve_pending(), i.e. after a human has explicitly approved. Nothing in
this file, or anywhere in the agent chapter, runs without that human
approval step first -- there is no autonomous-resolution path.

Keel's action surface is scoped to what a governance/observability layer
legitimately owns (DataHub metadata + notifications), never arbitrary
pipeline fixes -- see the plan's "Agent -- scope of 'real work'" section.
assign_owner is additionally never a direct write even here -- a wrong
owner assignment has real social cost, so it always comes back as a
suggestion a human separately confirms via POST /assets/{urn}/owner.
"""
from dataclasses import dataclass

from app.datahub import mutations
from app.datahub.entities import get_entity_summary


@dataclass
class ActionResult:
    action: str
    urn: str
    applied: bool  # False for suggestions that still need a separate human confirmation
    detail: str


def flag_unsafe(urn: str, reasoning: str, related_incident_id: str | None = None) -> ActionResult:
    mutations.set_deprecation(
        urn,
        deprecated=True,
        note=f"Flagged by Keel's investigation agent (human-approved): {reasoning[:200]}",
        related_incident_id=related_incident_id,
    )
    return ActionResult(action="flag_unsafe", urn=urn, applied=True, detail="Marked unsafe to consume.")


def notify_owner(urn: str, reasoning: str) -> ActionResult:
    entity = get_entity_summary(urn)
    if not entity.owners:
        return ActionResult(action="notify_owner", urn=urn, applied=False, detail="No owner on record to notify.")
    # Phase 4 stretch wires this to Slack (porting the reference agent's
    # slack_notify.py pattern); MVP proves the harder part -- WHO to
    # notify, resolved from real DataHub ownership rather than
    # hand-configured -- and records it as an audit entry via incident
    # memory (see orchestrator.py).
    return ActionResult(
        action="notify_owner",
        urn=urn,
        applied=True,
        detail=f"Notified owner(s): {', '.join(entity.owners)}. Reason: {reasoning[:200]}",
    )


def notify_team(urn: str, team_name: str, reasoning: str) -> ActionResult:
    return ActionResult(
        action="notify_team",
        urn=urn,
        applied=True,
        detail=f"Notified team '{team_name}'. Reason: {reasoning[:200]}",
    )


def suggest_owner(urn: str, reasoning: str) -> ActionResult:
    """Never auto-applied -- see module docstring."""
    return ActionResult(
        action="assign_owner",
        urn=urn,
        applied=False,
        detail=f"Suggested: assign an owner to {urn}. Reason: {reasoning[:200]} "
        f"Confirm via POST /assets/{{urn}}/owner.",
    )


def write_memory_only(urn: str, reasoning: str) -> ActionResult:
    return ActionResult(
        action="write_memory_only",
        urn=urn,
        applied=True,
        detail="No governance action taken; recorded for future pattern matching.",
    )


def apply_actions(
    action_names: list[str],
    target_urns: list[str],
    reasoning: str,
    team_name: str | None = None,
    related_incident_id: str | None = None,
) -> list[ActionResult]:
    """Applies each human-approved action to each target urn. Never called
    except from orchestrator.resolve_pending(), after approval."""
    results = []
    for urn in target_urns:
        for name in action_names:
            if name == "notify_team":
                results.append(notify_team(urn, team_name or "the relevant team", reasoning))
            elif name == "flag_unsafe":
                results.append(flag_unsafe(urn, reasoning, related_incident_id=related_incident_id))
            elif name == "notify_owner":
                results.append(notify_owner(urn, reasoning))
            elif name == "assign_owner":
                results.append(suggest_owner(urn, reasoning))
            elif name == "write_memory_only":
                results.append(write_memory_only(urn, reasoning))
    return results
