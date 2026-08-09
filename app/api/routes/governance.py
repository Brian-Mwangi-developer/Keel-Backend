from fastapi import APIRouter, Query

from app.api.schemas.governance import ActionResult, FlagUnsafeIn, OwnerIn
from app.datahub import mutations

router = APIRouter(prefix="/assets", tags=["governance"])


@router.post("/{urn:path}/flag-unsafe", response_model=ActionResult)
def flag_unsafe(urn: str, body: FlagUnsafeIn) -> ActionResult:
    """IDEA.md §5.5: 'flag affected assets as unsafe to consume so nothing
    new is built on broken data while it's being fixed.' Writes deprecation
    status -- visible to anyone browsing DataHub directly, not only Keel."""
    mutations.set_deprecation(urn, deprecated=True, note=body.note)
    return ActionResult(urn=urn, action="flag-unsafe", ok=True)


@router.post("/{urn:path}/unflag", response_model=ActionResult)
def unflag(urn: str) -> ActionResult:
    mutations.set_deprecation(urn, deprecated=False)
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
