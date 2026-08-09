from fastapi import APIRouter, Query

from app import state
from app.api.routes._shared import load_pipeline
from app.api.schemas.governance import ActionResult, FlagUnsafeIn, NotifyOwnersIn, NotifyOwnersOut, OwnerIn
from app.config import DATAHUB_UI_BASE
from app.datahub import mutations
from app.datahub.entities import get_entity_summary
from app.integrations import slack
from app.trust.engine import verdict_for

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
    hand-configured. Degrades gracefully (sent=False, reason explained)
    when Slack isn't connected yet -- see app/integrations/slack.py."""
    entity = get_entity_summary(urn)
    ctx = load_pipeline(urn, max_hops=1)
    score = ctx.scores.get(urn, 0)

    result = slack.send_alert(
        asset_name=entity.name,
        asset_urn=urn,
        score=score,
        verdict=verdict_for(score),
        owners=entity.owners,
        reason=body.reason or "Flagged for review in Keel.",
        datahub_url=f"{DATAHUB_UI_BASE}/dataset/{urn}",
    )
    return NotifyOwnersOut(**result)
