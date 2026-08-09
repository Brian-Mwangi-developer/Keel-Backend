from fastapi import APIRouter, Query

from app.api.schemas.owners import OwnerOut
from app.datahub.directory import list_owners

router = APIRouter(prefix="/owners", tags=["owners"])


@router.get("", response_model=list[OwnerOut])
def get_owners(query: str = Query("*"), limit: int = Query(50, ge=1, le=200)) -> list[OwnerOut]:
    """Real CorpUser/CorpGroup entities from this DataHub instance -- the
    'assign an owner' UI picks from these instead of free-typing a URN
    that might not resolve to anything real."""
    return [OwnerOut(**o) for o in list_owners(query=query, limit=limit)]
