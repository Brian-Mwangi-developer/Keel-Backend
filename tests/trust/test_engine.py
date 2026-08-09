"""Synthetic-graph unit tests for app/trust/engine.py -- covers cases the
keel-ui fixture doesn't exercise (cycles, multiple upstreams, band
boundaries, root-cause walking) with small, hand-built graphs."""
from app.trust.engine import (
    _round_half_up,
    compute_asset_scores,
    compute_pipeline_trust_index,
    explain_asset_score,
    explain_root_cause,
    get_downstream_assets,
    verdict_for,
)
from app.trust.model import MODEL, band_of
from app.trust.types import AssetNode, Hygiene, RuleInput

PERFECT = Hygiene(freshness=1, stability=1, ownership=1, docs=1)


def node(urn: str, upstream: tuple[str, ...] = (), hygiene: Hygiene = PERFECT) -> AssetNode:
    return AssetNode(urn=urn, name=urn, kind="Table", platform="test", hygiene=hygiene, upstream_urns=upstream)


def test_no_upstream_perfect_hygiene_scores_100():
    graph = {"a": node("a")}
    scores = compute_asset_scores(graph, rules=[])
    assert scores["a"] == 100


def test_upstream_cap_uses_weakest_parent():
    """A downstream asset's ceiling is min(upstream) + hop_recovery, even
    with multiple upstreams -- the weakest one governs."""
    graph = {
        "good_parent": node("good_parent"),
        "bad_parent": node("bad_parent", hygiene=Hygiene(0, 0, 0, 0)),
        "child": node("child", upstream=("good_parent", "bad_parent")),
    }
    scores = compute_asset_scores(graph, rules=[])
    assert scores["bad_parent"] < scores["good_parent"]
    assert scores["child"] == min(scores["good_parent"], scores["bad_parent"] + MODEL.hop_recovery)


def test_own_health_floor_applies_when_no_upstream_cap_binds():
    """When own_health is already below ctx + hop_recovery, the asset's own
    hygiene/validity governs -- the cap never binds."""
    graph = {"a": node("a", hygiene=Hygiene(0.5, 0.5, 0.5, 0.5))}
    scores = compute_asset_scores(graph, rules=[])
    expected_hygiene = sum(
        [MODEL.weights.freshness, MODEL.weights.stability, MODEL.weights.ownership, MODEL.weights.docs]
    ) * 0.5
    assert scores["a"] == _round_half_up(expected_hygiene)  # validity=1 (no rules) -> own == hygiene


def test_failing_critical_rule_zeroes_validity():
    graph = {"a": node("a")}
    rules = [RuleInput(id="r1", asset_urn="a", severity="critical", passing=False)]
    scores = compute_asset_scores(graph, rules)
    # own = hygiene * validity_floor when validity is 0
    assert scores["a"] == _round_half_up(100 * MODEL.validity_floor)


def test_failing_warning_rule_only_partially_reduces_validity():
    graph = {"a": node("a")}
    rules = [
        RuleInput(id="r1", asset_urn="a", severity="warning", passing=False),
        RuleInput(id="r2", asset_urn="a", severity="warning", passing=True),
    ]
    scores = compute_asset_scores(graph, rules)
    validity = 0.5  # 1 of 2 rules passing
    expected = _round_half_up(100 * (MODEL.validity_floor + (1 - MODEL.validity_floor) * validity))
    assert scores["a"] == expected


def test_cycle_does_not_infinite_loop_and_returns_100_on_revisit():
    """Matches the JS reference's own cycle-safety choice: a node revisited
    within the current recursion path resolves to 100 rather than deadlock
    or raise -- real lineage graphs can have cycles (e.g. a
    self-referential materialized view)."""
    graph = {
        "a": node("a", upstream=("b",)),
        "b": node("b", upstream=("a",)),
    }
    scores = compute_asset_scores(graph, rules=[])
    assert scores["a"] == 100
    assert scores["b"] == 100


def test_get_downstream_assets_is_transitive():
    graph = {
        "a": node("a"),
        "b": node("b", upstream=("a",)),
        "c": node("c", upstream=("b",)),
    }
    assert set(get_downstream_assets(graph, "a")) == {"b", "c"}


def test_pipeline_trust_index_weights_by_downstream_count():
    """An asset nothing depends on and an asset three things depend on
    should NOT contribute equally to the index."""
    graph = {
        "hub": node("hub", hygiene=Hygiene(0, 0, 0, 0)),
        "leaf1": node("leaf1", upstream=("hub",)),
        "leaf2": node("leaf2", upstream=("hub",)),
        "isolated": node("isolated"),
    }
    scores = compute_asset_scores(graph, rules=[])
    index = compute_pipeline_trust_index(graph, scores)
    # hub is weighted 1+2=3, each leaf 1, isolated 1 -- hub's low score
    # should pull the index down more than a naive unweighted average would.
    naive_average = round(sum(scores.values()) / len(scores))
    assert index <= naive_average


def test_root_cause_walks_past_a_purely_inherited_cap():
    """A three-hop chain where only the root has bad hygiene -- root_cause
    for the far downstream asset should point back at the root, not at the
    intermediate node (which is merely inheriting)."""
    graph = {
        "root": node("root", hygiene=Hygiene(0, 0, 0, 0)),
        "mid": node("mid", upstream=("root",)),
        "leaf": node("leaf", upstream=("mid",)),
    }
    scores = compute_asset_scores(graph, rules=[])
    root_cause = explain_root_cause(graph, rules=[], scores=scores, urn="leaf")
    assert root_cause.urn == "root"
    assert root_cause.hops == 2


def test_explain_asset_score_reports_no_capped_by_when_own_health_governs():
    graph = {"a": node("a", hygiene=Hygiene(0.5, 0.5, 0.5, 0.5))}
    scores = compute_asset_scores(graph, rules=[])
    breakdown = explain_asset_score(graph, rules=[], scores=scores, urn="a")
    assert breakdown.capped_by is None


def test_verdict_for_matches_band_boundaries():
    assert band_of(MODEL.bands.good) == "good"
    assert verdict_for(MODEL.bands.good) == "safe to use"
    assert band_of(MODEL.bands.good - 1) == "warn"
    assert verdict_for(MODEL.bands.warn) == "use with care"
    assert verdict_for(MODEL.bands.warn - 1) == "don't trust today"
