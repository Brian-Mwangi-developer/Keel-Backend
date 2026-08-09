from fastapi import APIRouter, Query

from app.api.routes._shared import load_pipeline
from app.api.schemas.sources import ConnectSourceIn, ConnectSourceOut, SourceOut
from app.config import DEFAULT_MAX_HOPS, DEFAULT_PIPELINE_ROOT_URN
from app.datahub.mutations import register_dataset

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=list[SourceOut])
def list_sources(
    root_urn: str = Query(DEFAULT_PIPELINE_ROOT_URN),
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
) -> list[SourceOut]:
    """Derives connected sources from the discovered asset graph rather
    than a separate fixture -- a 'source' here is any distinct platform
    Keel found while walking lineage, not a hand-configured list."""
    ctx = load_pipeline(root_urn, max_hops)
    by_platform: dict[str, list[str]] = {}
    for node in ctx.graph.values():
        by_platform.setdefault(node.platform, []).append(node.kind)
    return [
        SourceOut(platform=platform, asset_count=len(kinds), kinds=sorted(set(kinds)))
        for platform, kinds in by_platform.items()
    ]


@router.post("", response_model=ConnectSourceOut, status_code=201)
def connect_source(body: ConnectSourceIn) -> ConnectSourceOut:
    """IDEA.md §5/§6: 'Connect a dataset... one action demonstrates the
    entire ingestion path.' Generic across platforms -- nothing here is
    specific to any one pipeline."""
    urn = register_dataset(
        platform=body.platform,
        name=body.name,
        description=body.description,
        owner_urn=body.owner_urn,
        upstream_urns=body.upstream_urns,
    )
    return ConnectSourceOut(urn=urn)
