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

notify_owner/notify_team actually send to Slack (not a stub) -- they
resolve the target channel via app.notifications.department_routing (the
same store the Settings > Notification routing page manages) and post a
simulated "@Display Name"/"@Team" mention in plain text, since there's no
real DataHub<->Slack user-id mapping on this build to build a true
Slack <@Uxxxx> tag from. If no channel is routed yet for the owner's domain
or the recommended team name, the ActionResult comes back with
applied=False and says so explicitly, instead of silently pretending it
sent -- same graceful-degrade posture as app/integrations/slack.py.
"""
from dataclasses import dataclass

from app.config import DATAHUB_UI_BASE
from app.datahub import mutations
from app.datahub.directory import get_owner_display_name
from app.datahub.entities import get_entity_summary
from app.integrations import slack
from app.notifications import department_routing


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

    owner_names = [get_owner_display_name(o) for o in entity.owners]
    # Real Slack user IDs for each owner aren't connected on this build (no
    # DataHub<->Slack user mapping exists yet -- see
    # app/integrations/slack.py's docstring on the same CorpGroup gap), so
    # the mention is a simulated "@Display Name" in plain text rather than a
    # real Slack <@Uxxxx> tag -- still names exactly who's being notified,
    # same as a real @-mention would read to anyone in the channel.
    mention = " ".join(f"@{n}" for n in owner_names)
    text = f"{mention}\n\n{reasoning[:500]}"

    channel = department_routing.channel_for_domain(entity.domain) if entity.domain else None
    if channel is None:
        return ActionResult(
            action="notify_owner",
            urn=urn,
            applied=False,
            detail=f"Would notify owner(s) {', '.join(owner_names)}, but no Slack channel is routed for domain "
            f"'{entity.domain or 'none'}' yet -- add one in Settings > Notification routing.",
        )

    result = slack.send_to_channel(
        channel_id=channel.slack_channel_id,
        text=text,
        blocks=[
            {"type": "section", "text": {"type": "mrkdwn", "text": text}},
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open in DataHub"},
                        "url": f"{DATAHUB_UI_BASE}/dataset/{urn}",
                    }
                ],
            },
        ],
    )
    if result["sent"]:
        return ActionResult(
            action="notify_owner",
            urn=urn,
            applied=True,
            detail=f"Sent to #{channel.department} Slack, notifying {', '.join(owner_names)}: {reasoning[:200]}",
        )
    return ActionResult(
        action="notify_owner",
        urn=urn,
        applied=False,
        detail=f"Tried to notify {', '.join(owner_names)} in #{channel.department} Slack but it failed: {result['reason']}",
    )


def notify_team(urn: str, team_name: str, reasoning: str) -> ActionResult:
    mention = f"@{team_name}"
    text = f"{mention}\n\n{reasoning[:500]}"

    channel = department_routing.channel_for_department(team_name)
    if channel is None:
        return ActionResult(
            action="notify_team",
            urn=urn,
            applied=False,
            detail=f"Would notify team '{team_name}', but no Slack channel is routed for it yet -- "
            f"add one in Settings > Notification routing.",
        )

    result = slack.send_to_channel(
        channel_id=channel.slack_channel_id,
        text=text,
        blocks=[
            {"type": "section", "text": {"type": "mrkdwn", "text": text}},
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open in DataHub"},
                        "url": f"{DATAHUB_UI_BASE}/dataset/{urn}",
                    }
                ],
            },
        ],
    )
    if result["sent"]:
        return ActionResult(
            action="notify_team",
            urn=urn,
            applied=True,
            detail=f"Sent to #{team_name} Slack: {reasoning[:200]}",
        )
    return ActionResult(
        action="notify_team",
        urn=urn,
        applied=False,
        detail=f"Tried to notify team '{team_name}' in Slack but it failed: {result['reason']}",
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
