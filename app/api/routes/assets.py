from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from app.api.routes._shared import load_pipeline
from app.api.schemas.assets import (
    AssetDetailOut,
    AssetOut,
    BlastRadiusEntryOut,
    BreakdownOut,
    FailedRuleOut,
    HygienePartOut,
    LineageEdgeOut,
    LineageNodeOut,
    LineageOut,
    QuickViewOut,
    RootCauseOut,
    UpstreamRefOut,
)
from app.api.schemas.governance import FlagHistoryEntryOut
from app.api.schemas.rules import RuleOut
from app.config import DEFAULT_MAX_HOPS
from app.datahub.lineage import get_downstream, get_upstream
from app.datahub.mutations import get_flag_history
from app.datahub.validity import get_assertions_for_asset
from app.trust.engine import explain_asset_score, explain_root_cause, get_downstream_assets, verdict_for
from app.trust.model import band_of

router = APIRouter(prefix="/assets", tags=["assets"])


def _asset_out(urn: str, ctx) -> AssetOut:
    node = ctx.graph[urn]
    entity = ctx.entities[urn]
    score = ctx.scores[urn]
    return AssetOut(
        urn=urn,
        name=node.name,
        kind=node.kind,
        platform=node.platform,
        domain=entity.domain,
        owners=entity.owners,
        tags=entity.tags,
        score=score,
        band=band_of(score),
        verdict=verdict_for(score),
    )


@router.get("", response_model=list[AssetOut])
def list_assets(
    root_urn: str = Query(..., description="Any asset URN -- scores every asset connected to it"),
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
    domain: str | None = Query(None),
    platform: str | None = Query(None),
    tag: str | None = Query(None),
) -> list[AssetOut]:
    """Discovers and scores every asset connected to `root_urn` -- nothing
    here is a fixed list; whatever DataHub's lineage graph returns for this
    root is what's returned (see app/trust/adapter.py). domain/platform/tag
    are simple post-filters over that discovered set, not a separate
    fixture."""
    ctx = load_pipeline(root_urn, max_hops)

    out = [_asset_out(urn, ctx) for urn in ctx.graph]
    if domain:
        out = [a for a in out if a.domain == domain]
    if platform:
        out = [a for a in out if a.platform == platform]
    if tag:
        out = [a for a in out if tag in a.tags]
    return out


@router.get("/{urn:path}/breakdown", response_model=BreakdownOut)
def get_breakdown(
    urn: str,
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
) -> BreakdownOut:
    """The drill-in decomposition (IDEA.md §5.3): what its own health was,
    what its failing checks cost it, which upstream asset capped it and by
    how much, and where the damage actually originates."""
    ctx = load_pipeline(urn, max_hops)
    if urn not in ctx.graph:
        raise HTTPException(status_code=404, detail=f"Asset not found or not connected to any lineage: {urn}")

    bd = explain_asset_score(ctx.graph, ctx.rules, ctx.scores, urn)
    root_cause = explain_root_cause(ctx.graph, ctx.rules, ctx.scores, urn)

    def upstream_ref(ref) -> UpstreamRefOut:
        return UpstreamRefOut(urn=ref.urn, name=ctx.graph[ref.urn].name, score=ref.score)

    return BreakdownOut(
        asset_urn=bd.asset_urn,
        parts=[HygienePartOut(key=p.key, label=p.label, max=p.max, got=p.got) for p in bd.parts],
        hygiene_total=bd.hygiene_total,
        validity=bd.validity,
        failed_rules=[FailedRuleOut(id=r.id, severity=r.severity) for r in bd.failed_rules],
        own=bd.own,
        upstream=[upstream_ref(u) for u in bd.upstream],
        ceiling=bd.ceiling,
        capped_by=upstream_ref(bd.capped_by) if bd.capped_by else None,
        final=bd.final,
        verdict=verdict_for(bd.final),
        root_cause=RootCauseOut(urn=root_cause.urn, name=ctx.graph[root_cause.urn].name, hops=root_cause.hops)
        if root_cause.urn != urn or root_cause.hops > 0
        else None,
    )


@router.get("/{urn:path}/lineage", response_model=LineageOut)
def get_lineage(
    urn: str,
    direction: Literal["both", "upstream", "downstream"] = Query("both"),
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
) -> LineageOut:
    """Feeds the constellation viz -- scored nodes + edges around `urn`."""
    ctx = load_pipeline(urn, max_hops)
    if urn not in ctx.graph:
        raise HTTPException(status_code=404, detail=f"Asset not found or not connected to any lineage: {urn}")

    if direction == "upstream":
        allowed = {urn} | {n.urn for n in get_upstream(urn, max_hops)}
    elif direction == "downstream":
        allowed = {urn} | {n.urn for n in get_downstream(urn, max_hops)}
    else:
        allowed = set(ctx.graph)
    allowed &= set(ctx.graph)

    nodes = [
        LineageNodeOut(
            urn=u,
            name=ctx.graph[u].name,
            kind=ctx.graph[u].kind,
            platform=ctx.graph[u].platform,
            score=ctx.scores[u],
            band=band_of(ctx.scores[u]),
            verdict=verdict_for(ctx.scores[u]),
        )
        for u in allowed
    ]
    edges = [
        LineageEdgeOut(from_urn=upstream_urn, to_urn=u)
        for u in allowed
        for upstream_urn in ctx.graph[u].upstream_urns
        if upstream_urn in allowed
    ]
    return LineageOut(nodes=nodes, edges=edges)


@router.get("/{urn:path}/quickview", response_model=QuickViewOut)
def get_quickview(
    urn: str,
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
) -> QuickViewOut:
    """Everything the drawer/quick-look UI needs in one call: asset header,
    breakdown, blast radius (with owners), and rules -- built for the
    client-side click-a-node-see-its-decomposition flow ."""
    ctx = load_pipeline(urn, max_hops)
    if urn not in ctx.graph:
        raise HTTPException(status_code=404, detail=f"Asset not found or not connected to any lineage: {urn}")

    base = _asset_out(urn, ctx)
    asset = AssetDetailOut(
        **base.model_dump(),
        upstream_urns=list(ctx.graph[urn].upstream_urns),
        downstream_count=len(get_downstream_assets(ctx.graph, urn)),
        fully_registered=ctx.entities[urn].fully_registered,
    )

    bd = explain_asset_score(ctx.graph, ctx.rules, ctx.scores, urn)
    root_cause = explain_root_cause(ctx.graph, ctx.rules, ctx.scores, urn)

    def upstream_ref(ref) -> UpstreamRefOut:
        return UpstreamRefOut(urn=ref.urn, name=ctx.graph[ref.urn].name, score=ref.score)

    breakdown = BreakdownOut(
        asset_urn=bd.asset_urn,
        parts=[HygienePartOut(key=p.key, label=p.label, max=p.max, got=p.got) for p in bd.parts],
        hygiene_total=bd.hygiene_total,
        validity=bd.validity,
        failed_rules=[FailedRuleOut(id=r.id, severity=r.severity) for r in bd.failed_rules],
        own=bd.own,
        upstream=[upstream_ref(u) for u in bd.upstream],
        ceiling=bd.ceiling,
        capped_by=upstream_ref(bd.capped_by) if bd.capped_by else None,
        final=bd.final,
        verdict=verdict_for(bd.final),
        root_cause=RootCauseOut(urn=root_cause.urn, name=ctx.graph[root_cause.urn].name, hops=root_cause.hops)
        if root_cause.urn != urn or root_cause.hops > 0
        else None,
    )

    blast_radius = [
        BlastRadiusEntryOut(
            urn=downstream_urn,
            name=ctx.graph[downstream_urn].name,
            kind=ctx.graph[downstream_urn].kind,
            platform=ctx.graph[downstream_urn].platform,
            score=ctx.scores[downstream_urn],
            band=band_of(ctx.scores[downstream_urn]),
            verdict=verdict_for(ctx.scores[downstream_urn]),
            owners=ctx.entities[downstream_urn].owners,
        )
        for downstream_urn in get_downstream_assets(ctx.graph, urn)
    ]
    blast_radius.sort(key=lambda b: b.score)

    rules = [
        RuleOut(
            id=s.id,
            asset_urn=s.asset_urn,
            column=s.column,
            description=s.description,
            severity=s.severity,
            has_run=s.has_run,
            passing=s.passing,
            last_run_millis=s.last_run_millis,
            row_count=s.row_count,
            unexpected_count=s.unexpected_count,
            native_results=s.native_results,
        )
        for s in get_assertions_for_asset(urn)
    ]

    flag_history = [FlagHistoryEntryOut(**e) for e in get_flag_history(urn)]

    return QuickViewOut(
        asset=asset, breakdown=breakdown, blast_radius=blast_radius, rules=rules, flag_history=flag_history
    )


@router.get("/{urn:path}/flag-history", response_model=list[FlagHistoryEntryOut])
def get_flag_history_route(urn: str) -> list[FlagHistoryEntryOut]:
    """Every flag/unflag event on this asset, each carrying when it was
    raised, when (and why) it was resolved, and which incident it relates
    to -- see app/datahub/mutations.py's set_deprecation."""
    return [FlagHistoryEntryOut(**e) for e in get_flag_history(urn)]


# Registered last, deliberately -- FastAPI/Starlette matches routes in
# registration order and {urn:path} is greedy (it captures slashes), so a
# generic /{urn:path} registered before /{urn:path}/breakdown or
# /{urn:path}/lineage would swallow those paths whole (the trailing
# "/breakdown" would be parsed as part of the URN itself and blow up
# urn-parsing downstream). The specific routes above MUST come first.
@router.get("/{urn:path}", response_model=AssetDetailOut)
def get_asset(
    urn: str,
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
) -> AssetDetailOut:
    ctx = load_pipeline(urn, max_hops)
    if urn not in ctx.graph:
        raise HTTPException(status_code=404, detail=f"Asset not found or not connected to any lineage: {urn}")

    base = _asset_out(urn, ctx)
    return AssetDetailOut(
        **base.model_dump(),
        upstream_urns=list(ctx.graph[urn].upstream_urns),
        downstream_count=len(get_downstream_assets(ctx.graph, urn)),
        fully_registered=ctx.entities[urn].fully_registered,
    )
