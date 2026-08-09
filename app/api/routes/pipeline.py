from fastapi import APIRouter, Query

from app import state
from app.api.routes._shared import load_pipeline
from app.api.schemas.pipeline import FeedEventOut, HistoryPointOut, MoverOut, PipelineOverviewOut
from app.config import DEFAULT_MAX_HOPS, DEFAULT_PIPELINE_ROOT_URN
from app.trust.model import band_of
from app.trust.engine import verdict_for

router = APIRouter(prefix="/pipeline", tags=["pipeline"])


@router.get("/overview", response_model=PipelineOverviewOut)
def get_overview(
    root_urn: str = Query(DEFAULT_PIPELINE_ROOT_URN, description="Any asset URN to compute a pipeline around"),
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
) -> PipelineOverviewOut:
    ctx = load_pipeline(root_urn, max_hops)

    names = {urn: node.name for urn, node in ctx.graph.items()}
    previous = state.record_snapshot(root_urn, ctx.scores, ctx.index, names=names)

    healthy = sum(1 for s in ctx.scores.values() if band_of(s) == "good")
    warn = sum(1 for s in ctx.scores.values() if band_of(s) == "warn")
    bad = sum(1 for s in ctx.scores.values() if band_of(s) == "bad")

    movers: list[MoverOut] = []
    for urn, score in ctx.scores.items():
        prev_score = previous.scores.get(urn) if previous else None
        delta = (score - prev_score) if prev_score is not None else None
        movers.append(
            MoverOut(urn=urn, name=ctx.graph[urn].name, current=score, previous=prev_score, delta=delta)
        )
    # Sorted by |delta| descending (biggest movers first); assets with no
    # prior observation sort last -- nothing has "moved" if there's nothing
    # to compare against yet.
    movers.sort(key=lambda m: abs(m.delta) if m.delta is not None else -1, reverse=True)

    history = [HistoryPointOut(t=t, v=v) for t, v in state.get_history(root_urn)]

    return PipelineOverviewOut(
        root_urn=root_urn,
        pipeline_trust_index=ctx.index,
        band=band_of(ctx.index),
        verdict=verdict_for(ctx.index),
        history=history,
        asset_count=len(ctx.graph),
        healthy_count=healthy,
        warn_count=warn,
        bad_count=bad,
        movers=movers,
    )


@router.get("/feed", response_model=list[FeedEventOut])
def get_feed(limit: int = Query(50, ge=1, le=300)) -> list[FeedEventOut]:
    """The Activity panel -- real score transitions and incident lifecycle
    events this process has observed, newest first. Call GET /pipeline/overview
    at least once first (it's what actually records score events); this
    route only reads the log."""
    return [FeedEventOut(**e) for e in state.get_feed(limit)]
