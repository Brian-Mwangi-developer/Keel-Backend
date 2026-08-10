from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Query

from app import state
from app.agent.memory import get_incident_patterns
from app.agent.notification_drafting import draft_department_messages_sync, draft_owner_alert_sync
from app.api.routes._shared import load_pipeline
from app.api.schemas.governance import ActionResult, FlagUnsafeIn, NotifyOwnersIn, NotifyOwnersOut, OwnerIn
from app.api.schemas.notifications import NotifyDepartmentResultOut, NotifyDepartmentsIn, NotifyDepartmentsOut
from app.config import DATAHUB_UI_BASE
from app.datahub import mutations
from app.datahub.directory import get_owner_display_name, get_owner_email
from app.datahub.entities import get_entity_summary
from app.datahub.validity import get_assertions_for_asset
from app.integrations import slack
from app.notifications import department_routing
from app.trust.engine import explain_root_cause, verdict_for

router = APIRouter(prefix="/assets", tags=["governance"])


@router.post("/{urn:path}/flag-unsafe", response_model=ActionResult)
def flag_unsafe(urn: str, body: FlagUnsafeIn) -> ActionResult:
    """IDEA.md §5.5: 'flag affected assets as unsafe to consume so nothing
    new is built on broken data while it's being fixed.' Writes deprecation
    status -- visible to anyone browsing DataHub directly, not only Keel --
    and logs a timestamped, incident-linked entry to flag history (see
    GET /assets/{urn}/flag-history)."""
    mutations.set_deprecation(urn, deprecated=True, note=body.note, related_incident_id=body.related_incident_id)
    entity = get_entity_summary(urn)
    state.log_event(kind="flagged", urn=urn, label=entity.name, detail=body.note or "flagged unsafe")
    return ActionResult(urn=urn, action="flag-unsafe", ok=True)


@router.post("/{urn:path}/unflag", response_model=ActionResult)
def unflag(urn: str, body: FlagUnsafeIn) -> ActionResult:
    """Clears the flag and resolves the most recent open flag-history entry
    in place (fills in resolved_at/resolved_note), so the record shows
    both when it was raised and when it was cleared."""
    mutations.set_deprecation(urn, deprecated=False, note=body.note, related_incident_id=body.related_incident_id)
    entity = get_entity_summary(urn)
    state.log_event(kind="unflagged", urn=urn, label=entity.name, detail=body.note or "unflagged")
    return ActionResult(urn=urn, action="unflag", ok=True)


@router.post("/{urn:path}/owner", response_model=ActionResult)
def assign_owner(urn: str, body: OwnerIn) -> ActionResult:
    """IDEA.md §5.5: 'assign an owner to an unowned asset and watch its
    score rise' -- ownership is 25% of own_health (see app/trust/model.py),
    so this is directly, visibly score-moving."""
    mutations.add_owner(urn, body.owner_urn, body.ownership_type)
    return ActionResult(urn=urn, action="assign-owner", ok=True)


@router.delete("/{urn:path}/owner", response_model=ActionResult)
def remove_owner(urn: str, owner_urn: str = Query(...)) -> ActionResult:
    # owner_urn as a query param, not a second :path segment -- two greedy
    # path converters in one route is ambiguous for Starlette to split.
    mutations.remove_owner(urn, owner_urn)
    return ActionResult(urn=urn, action="remove-owner", ok=True)


@router.post("/{urn:path}/notify-owners", response_model=NotifyOwnersOut)
def notify_owners(urn: str, body: NotifyOwnersIn) -> NotifyOwnersOut:
    """IDEA.md §5.4: 'One action alerts them all with the lineage context
    attached.' Owners are resolved from real DataHub ownership, never
    hand-configured, and shown by their real display name -- not the raw
    urn -- in the message. The message itself is AI-drafted (Qwen, same
    pattern as notify-departments below) to name the SPECIFIC failing check
    and its bad value, or the specific upstream root cause, instead of just
    restating the score. Degrades gracefully (sent=False, reason explained)
    when Slack isn't connected yet -- see app/integrations/slack.py."""
    entity = get_entity_summary(urn)
    ctx = load_pipeline(urn, max_hops=5)
    score = ctx.scores.get(urn, 0)
    verdict = verdict_for(score)

    root_cause = explain_root_cause(ctx.graph, ctx.rules, ctx.scores, urn)
    root_cause_name = ctx.graph[root_cause.urn].name if root_cause.urn in ctx.graph and root_cause.urn != urn else None

    # The failing check belongs to whichever asset is actually damaged --
    # the root cause, not necessarily the asset being alerted on, since a
    # capped-but-otherwise-healthy asset has no failing check of its own.
    failing_rule = next(
        (
            {"description": r.description, "column": r.column, "native_results": r.native_results}
            for r in get_assertions_for_asset(root_cause.urn)
            if r.has_run and not r.passing
        ),
        None,
    )
    patterns = get_incident_patterns(urn)
    prior_incident = patterns[-1] if patterns else None

    message = draft_owner_alert_sync(
        asset_name=entity.name,
        asset_urn=urn,
        score=score,
        verdict=verdict,
        is_pii="pii" in entity.tags,
        failing_rule=failing_rule,
        root_cause_name=root_cause_name,
        prior_incident=prior_incident,
    )
    if body.reason:
        message = f"{message}\n\n{body.reason}"

    owner_names = [get_owner_display_name(o) for o in entity.owners]
    notified_at = datetime.now(timezone(timedelta(hours=3))).strftime("%b %-d, %Y %-I:%M %p GMT+3")

    result = slack.send_alert(
        asset_name=entity.name,
        asset_urn=urn,
        score=score,
        verdict=verdict,
        owners=owner_names,
        reason=message,
        notified_at=notified_at,
        datahub_url=f"{DATAHUB_UI_BASE}/dataset/{urn}",
    )
    return NotifyOwnersOut(sent=result["sent"], channel=result["channel"], reason=result["reason"], owners=entity.owners)


@router.post("/{urn:path}/notify-departments", response_model=NotifyDepartmentsOut)
def notify_departments(urn: str, body: NotifyDepartmentsIn) -> NotifyDepartmentsOut:
    """Sends one AI-drafted, audience-appropriate Slack message per
    department that cares about this asset: the department matching its own
    DataHub domain (the owner -- gets the technical message), plus every
    department declared as an "interested consumer" of it (downstream
    dependents with no lineage edge yet -- get the plain-English message).
    See app/agent/notification_drafting.py for the drafting boundary: this
    route is the only place a message it drafts is ever actually sent, and
    only because a human explicitly called this endpoint. Nothing here
    flags, fixes, or resolves anything -- notify is the entire action."""
    entity = get_entity_summary(urn)
    ctx = load_pipeline(urn, max_hops=1)
    score = ctx.scores.get(urn, 0)
    verdict = verdict_for(score)
    is_pii = "pii" in entity.tags

    channels = department_routing.list_channels()
    owning_channel = department_routing.channel_for_domain(entity.domain) if entity.domain else None
    interested_domains = department_routing.interested_domains_for(urn)
    interested_channels = [c for c in channels if c.domain_urn in interested_domains]

    target_channels = ([owning_channel] if owning_channel else []) + interested_channels
    if not target_channels:
        return NotifyDepartmentsOut(results=[])

    failing_rule = next(
        (
            {"description": r.description, "column": r.column, "native_results": r.native_results}
            for r in get_assertions_for_asset(urn)
            if r.has_run and not r.passing
        ),
        None,
    )
    patterns = get_incident_patterns(urn)
    prior_incident = patterns[-1] if patterns else None
    owner_email = next((get_owner_email(o) for o in entity.owners if get_owner_email(o)), None)

    messages = draft_department_messages_sync(
        asset_name=entity.name,
        asset_urn=urn,
        score=score,
        verdict=verdict,
        is_pii=is_pii,
        failing_rule=failing_rule,
        prior_incident=prior_incident,
        departments=[c.department for c in target_channels],
        owning_department=owning_channel.department if owning_channel else None,
    )

    datahub_url = f"{DATAHUB_UI_BASE}/dataset/{urn}"
    results: list[NotifyDepartmentResultOut] = []
    for channel in target_channels:
        text = messages.get(channel.department, "")
        if channel is owning_channel and owner_email:
            text = f"{text}\n\nOwner: {owner_email}"
        blocks = [
            {"type": "section", "text": {"type": "mrkdwn", "text": text}},
            {
                "type": "actions",
                "elements": [{"type": "button", "text": {"type": "plain_text", "text": "Open in DataHub"}, "url": datahub_url}],
            },
        ]
        send_result = slack.send_to_channel(channel_id=channel.slack_channel_id, text=text, blocks=blocks)
        results.append(
            NotifyDepartmentResultOut(
                department=channel.department,
                sent=send_result["sent"],
                channel=send_result["channel"],
                reason=send_result["reason"],
            )
        )

    sent_to = ", ".join(r.department for r in results if r.sent)
    state.log_event(
        kind="investigating",  # closest existing feed kind to "a notification went out" -- no dedicated kind yet
        urn=urn,
        label=entity.name,
        detail=f"notified {sent_to}" if sent_to else "notify-departments attempted, nothing sent",
    )
    return NotifyDepartmentsOut(results=results)
