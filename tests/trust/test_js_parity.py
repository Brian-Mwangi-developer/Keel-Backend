"""
Objective proof that app/trust/engine.py is a faithful port of keel-ui's
reference algorithm, not just a plausible-looking rewrite. Per the plan:
this must pass before Phase 1 counts as done.
"""
from tests.trust.conftest import build_graph, build_rules, load_fixture

from app.trust.engine import compute_asset_scores, compute_pipeline_trust_index


def test_baseline_scores_match_js_reference():
    fixture = load_fixture()
    graph = build_graph(fixture)
    rules = build_rules(fixture, failing_rule_ids=set())

    scores = compute_asset_scores(graph, rules)

    assert scores == fixture["baseline_scores"]
    assert compute_pipeline_trust_index(graph, scores) == fixture["baseline_index"]


def test_incident_cascade_matches_js_reference():
    """The documented incident scenario from keel-ui's own README: injecting
    one bad row produces 19 -> 33 -> 47 -> 61 down the chain, while
    trips_raw on the untouched branch stays at its baseline (90)."""
    fixture = load_fixture()
    graph = build_graph(fixture)
    rules = build_rules(fixture, failing_rule_ids={"r1"})

    scores = compute_asset_scores(graph, rules)

    assert scores == fixture["incident_scores"]
    assert compute_pipeline_trust_index(graph, scores) == fixture["incident_index"]

    # The human-readable assertion the plan calls for, not just a raw dict
    # comparison -- this is the exact cascade keel-ui's README documents.
    assert scores["driver_location_events"] == 19
    assert scores["driver_surge_features"] == 33
    assert scores["dynamic_pricing_decisions"] == 47
    assert scores["exec_revenue_daily"] == 61
    assert scores["surge_predictor_v3"] == 61
    assert scores["trips_raw"] == 90  # unaffected parallel branch stays flat
