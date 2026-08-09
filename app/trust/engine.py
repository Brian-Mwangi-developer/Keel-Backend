"""
The trust engine 

Pure Python: nothing here imports from app/datahub/*. That boundary is what
makes this module unit-testable in isolation (tests/trust/test_engine.py)
and JS-parity-testable against the original algorithm
(tests/trust/test_js_parity.py) with no live DataHub call involved.
trust/adapter.py is the only bridge between this module and real data.
"""
import math
from typing import Literal

from app.trust.model import MODEL, band_of
from app.trust.types import (
    AssetNode,
    Breakdown,
    HygienePart,
    RootCause,
    RuleInput,
    UpstreamRef,
)

def _round_half_up(x: float) -> int:
    """All values in this module are non-negative, so floor(x + 0.5)
    reproduces Math.round's behavior exactly and keeps this port faithful
    to the reference algorithm at every boundary, not just in aggregate."""
    return math.floor(x + 0.5)


Verdict = Literal["safe to use", "use with care", "don't trust today"]

_VERDICT_BY_BAND: dict[str, Verdict] = {
    "good": "safe to use",
    "warn": "use with care",
    "bad": "don't trust today",
}


def verdict_for(score: float) -> Verdict:
    """The plain-language string that must accompany every score (IDEA.md
    §5.1: 'A number never appears without the words that interpret it').
    Sits next to band_of()'s internal good/warn/bad classification as the
    actual user-facing string."""
    return _VERDICT_BY_BAND[band_of(score)]


def _validity_of(asset_urn: str, rules_by_asset: dict[str, list[RuleInput]]) -> float:
    """Ports validityOf: fraction of this asset's own rules passing. A
    failing CRITICAL rule zeroes it -- the asset is actively emitting data
    that violates a contract it declared, so nothing downstream should
    trust it. No rules attached at all -> full validity (nothing to fail)."""
    mine = rules_by_asset.get(asset_urn, [])
    if not mine:
        return 1.0
    failed = [r for r in mine if not r.passing]
    if any(r.severity == "critical" for r in failed):
        return 0.0
    return (len(mine) - len(failed)) / len(mine)


def _hygiene_total(node: AssetNode) -> float:
    w = MODEL.weights
    h = node.hygiene
    return w.freshness * h.freshness + w.stability * h.stability + w.ownership * h.ownership + w.docs * h.docs


def _own_health(node: AssetNode, validity: float) -> float:
    hygiene = _hygiene_total(node)
    return hygiene * (MODEL.validity_floor + (1 - MODEL.validity_floor) * validity)


def compute_asset_scores(graph: dict[str, AssetNode], rules: list[RuleInput]) -> dict[str, int]:
    """Recursively resolves every asset's
    score:

        own   = hygiene * (validity_floor + (1 - validity_floor) * validity)
        ctx   = min(score of each upstream) if any upstream, else 100
        score = round(min(own, ctx + hop_recovery))

    Cycle guard matches the JS exactly: a node revisited within the current
    recursion path returns 100 (i.e. "assume innocent" rather than deadlock
    or raise) -- lineage graphs can and do have cycles in the wild (e.g. a
    self-referential materialized view), and the JS reference already
    chose this as the safe default.
    """
    rules_by_asset: dict[str, list[RuleInput]] = {}
    for r in rules:
        rules_by_asset.setdefault(r.asset_urn, []).append(r)

    out: dict[str, int] = {}

    def resolve(urn: str, seen: frozenset[str]) -> int:
        if urn in out:
            return out[urn]
        if urn in seen:
            return 100
        seen = seen | {urn}
        node = graph[urn]
        validity = _validity_of(urn, rules_by_asset)
        own = _own_health(node, validity)
        ctx = min((resolve(u, seen) for u in node.upstream_urns), default=100)
        score = _round_half_up(min(own, ctx + MODEL.hop_recovery))
        out[urn] = score
        return score

    for urn in graph:
        resolve(urn, frozenset())
    return out


def _build_downstream_index(graph: dict[str, AssetNode]) -> dict[str, list[str]]:
    """Reverse adjacency, built once -- the JS does a linear scan over a
    7-node fixture array on every call, which doesn't scale to a live,
    arbitrarily large DataHub graph."""
    index: dict[str, list[str]] = {urn: [] for urn in graph}
    for urn, node in graph.items():
        for upstream_urn in node.upstream_urns:
            index.setdefault(upstream_urn, []).append(urn)
    return index


def get_downstream_assets(graph: dict[str, AssetNode], urn: str) -> list[str]:
    """Every asset (transitively) built from `urn`."""
    downstream_index = _build_downstream_index(graph)
    acc: set[str] = set()
    stack = list(downstream_index.get(urn, []))
    while stack:
        candidate = stack.pop()
        if candidate not in acc:
            acc.add(candidate)
            stack.extend(downstream_index.get(candidate, []))
    return list(acc)


def compute_pipeline_trust_index(graph: dict[str, AssetNode], scores: dict[str, int]) -> int:
    """Downstream-weighted average: assets more
    things depend on move the number more. Named after the number's actual
    on-screen label ('Pipeline Trust Index')."""
    downstream_index = _build_downstream_index(graph)

    def downstream_count(urn: str) -> int:
        acc: set[str] = set()
        stack = list(downstream_index.get(urn, []))
        while stack:
            candidate = stack.pop()
            if candidate not in acc:
                acc.add(candidate)
                stack.extend(downstream_index.get(candidate, []))
        return len(acc)

    num = 0.0
    den = 0.0
    for urn in graph:
        weight = 1 + downstream_count(urn)
        num += scores[urn] * weight
        den += weight
    return _round_half_up(num / den) if den else 0


def explain_asset_score(
    graph: dict[str, AssetNode],
    rules: list[RuleInput],
    scores: dict[str, int],
    urn: str,
) -> Breakdown:
    """Ports Estate.breakdown -- the drill-in decomposition (IDEA.md §5.3):
    what its own health was, what its failing checks cost it, which
    specific upstream asset capped it and by how much."""
    rules_by_asset: dict[str, list[RuleInput]] = {}
    for r in rules:
        rules_by_asset.setdefault(r.asset_urn, []).append(r)

    node = graph[urn]
    w = MODEL.weights
    h = node.hygiene
    parts = [
        HygienePart("freshness", "Freshness", w.freshness, w.freshness * h.freshness),
        HygienePart("stability", "Schema", w.stability, w.stability * h.stability),
        HygienePart("ownership", "Ownership", w.ownership, w.ownership * h.ownership),
        HygienePart("docs", "Documented", w.docs, w.docs * h.docs),
    ]
    hygiene_total = sum(p.got for p in parts)

    mine = rules_by_asset.get(urn, [])
    failed = [r for r in mine if not r.passing]
    validity = _validity_of(urn, rules_by_asset)
    own = hygiene_total * (MODEL.validity_floor + (1 - MODEL.validity_floor) * validity)

    upstream = sorted(
        (UpstreamRef(u, scores[u]) for u in node.upstream_urns),
        key=lambda ref: ref.score,
    )
    ctx = upstream[0].score if upstream else 100
    ceiling = ctx + MODEL.hop_recovery
    capped_by = upstream[0] if upstream and ceiling < own else None

    return Breakdown(
        asset_urn=urn,
        parts=parts,
        hygiene_total=hygiene_total,
        validity=validity,
        failed_rules=failed,
        own=own,
        upstream=upstream,
        ceiling=ceiling,
        capped_by=capped_by,
        final=scores[urn],
    )


def explain_root_cause(
    graph: dict[str, AssetNode],
    rules: list[RuleInput],
    scores: dict[str, int],
    urn: str,
) -> RootCause:
    """Not present in the keel-ui JS reference. Follows capped_by
    recursively from `urn` until it reaches a node whose cap isn't itself
    upstream-driven -- i.e. the node whose OWN hygiene/validity is what's
    actually damaged, as opposed to a node merely inheriting someone else's
    damage. That terminal node is the root cause. Needed by
    app/agent/classify.py to file one incident per root cause rather than
    one per affected downstream asset (a single upstream break can push
    many assets below the warning band at once)."""
    current = urn
    hops = 0
    visited = {urn}
    while True:
        breakdown = explain_asset_score(graph, rules, scores, current)
        if breakdown.capped_by is None:
            return RootCause(urn=current, hops=hops)
        next_urn = breakdown.capped_by.urn
        if next_urn in visited:
            # Cycle guard, mirroring compute_asset_scores' own cycle
            # safety -- stop at the last node seen rather than loop forever.
            return RootCause(urn=current, hops=hops)
        visited.add(next_urn)
        current = next_urn
        hops += 1
