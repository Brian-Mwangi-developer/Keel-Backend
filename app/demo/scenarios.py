"""
Three fixed, named "inject bad event" scenarios for the rehearsed demo --
not a generic "type any value on any column" mechanism (that already
exists, see app/uploads/check_runner.py, and is a separate, real path for
the upload-driven demo). This module exists so the presenter can pick a
scenario from a Select in the UI and hit "Test," and have it write a real,
self-reported failing assertion result to DataHub via the exact same
report_assertion_result() call check_runner.py already uses -- the
dashboard, lineage graph, and Activity feed all react for real, live,
with no new scoring logic anywhere.

Every scenario here is a NOTIFICATION-triggering event, not something Keel
resolves on its own -- injecting one only makes a real check fail and
score drop; nothing in this module writes a fix, flags an asset, or sends
a notification. Those stay separate, human-triggered actions
(POST /assets/{urn}/flag-unsafe, /notify-owners, /notify-departments),
same as everywhere else in this codebase.
"""
from dataclasses import dataclass

from app.datahub.mutations import RuleSpec, create_or_update_rule, report_assertion_result

DRIVER_SURGE_FEATURES_URN = "urn:li:dataset:(urn:li:dataPlatform:snowflake,trust_layer_db.public.driver_surge_features,PROD)"
PRICING_DECISIONS_URN = "urn:li:dataset:(urn:li:dataPlatform:snowflake,trust_layer_db.public.dynamic_pricing_decisions,PROD)"

DEMAND_INDEX_ASSERTION_URN = "urn:li:assertion:trust-layer-demand-index-range-check"
SUPPLY_INDEX_ASSERTION_ID = "keel-demo-supply-index-range-check"
SURGE_MULTIPLIER_ASSERTION_ID = "keel-demo-surge-multiplier-ceiling-check"


@dataclass
class InjectScenario:
    id: str
    label: str
    description: str
    asset_urn: str
    assertion_urn: str
    column: str
    row_count: int
    unexpected_count: int
    native_results: dict[str, str]


SCENARIOS: list[InjectScenario] = [
    InjectScenario(
        id="demand-spike",
        label="Demand index out of range",
        description=(
            "driver_surge_features.demand_index reports 1.42, outside its "
            "valid [0.0, 1.0] range. A critical check, so validity zeroes "
            "out entirely and the failure caps everything downstream: "
            "dynamic_pricing_decisions and exec_revenue_daily both drop."
        ),
        asset_urn=DRIVER_SURGE_FEATURES_URN,
        assertion_urn=DEMAND_INDEX_ASSERTION_URN,
        column="demand_index",
        row_count=10,
        unexpected_count=3,
        native_results={"max_seen": "1.42"},
    ),
    InjectScenario(
        id="supply-collapse",
        label="Supply index went negative",
        description=(
            "driver_surge_features.supply_index reports -0.35 -- a "
            "physically impossible value. Same asset as the demand-index "
            "scenario, different column, so it demonstrates a second, "
            "independent way the same table can fail."
        ),
        asset_urn=DRIVER_SURGE_FEATURES_URN,
        assertion_urn=f"urn:li:assertion:{SUPPLY_INDEX_ASSERTION_ID}",
        column="supply_index",
        row_count=10,
        unexpected_count=2,
        native_results={"min_seen": "-0.35"},
    ),
    InjectScenario(
        id="surge-ceiling",
        label="Pricing decisions spiking past the surge ceiling",
        description=(
            "dynamic_pricing_decisions.surge_multiplier reports 9.8, "
            "past its 5.0x ceiling -- a pricing-facing break, directly "
            "relevant to Marketing and Sales as interested consumers of "
            "this pipeline's output, not just Engineering."
        ),
        asset_urn=PRICING_DECISIONS_URN,
        assertion_urn=f"urn:li:assertion:{SURGE_MULTIPLIER_ASSERTION_ID}",
        column="surge_multiplier",
        row_count=25,
        unexpected_count=4,
        native_results={"max_seen": "9.8"},
    ),
]

_SCENARIOS_BY_ID = {s.id: s for s in SCENARIOS}


def get_scenario(scenario_id: str) -> InjectScenario | None:
    return _SCENARIOS_BY_ID.get(scenario_id)


def register_scenario_rules() -> None:
    """Registers the 2 NEW assertion definitions the supply-collapse and
    surge-ceiling scenarios need (demand-spike reuses the pipeline's
    already-existing, already-critical-tagged assertion). Idempotent --
    fixed assertion_ids, safe to re-run. Call once from a setup script;
    scenario injection itself (below) never creates a rule, only
    self-reports a result against one that already exists."""
    create_or_update_rule(
        RuleSpec(
            asset_urn=DRIVER_SURGE_FEATURES_URN,
            column="supply_index",
            operator="between",
            min_value="0.0",
            max_value="1.0",
            severity="critical",
            description="supply_index must fall within [0.0, 1.0].",
        ),
        assertion_id=SUPPLY_INDEX_ASSERTION_ID,
    )
    create_or_update_rule(
        RuleSpec(
            asset_urn=PRICING_DECISIONS_URN,
            column="surge_multiplier",
            operator="less_than_or_equal_to",
            value="5.0",
            severity="critical",
            description="surge_multiplier must never exceed the 5.0x ceiling.",
        ),
        assertion_id=SURGE_MULTIPLIER_ASSERTION_ID,
    )


def inject(scenario_id: str) -> InjectScenario | None:
    """Self-reports a FAILING result for the named scenario's assertion --
    the same report_assertion_result() call check_runner.py uses after a
    real row edit, just with a pre-authored payload instead of a live-typed
    one. Returns None if scenario_id isn't recognized (the route maps that
    to a 404)."""
    scenario = get_scenario(scenario_id)
    if scenario is None:
        return None
    report_assertion_result(
        assertion_urn=scenario.assertion_urn,
        dataset_urn=scenario.asset_urn,
        passed=False,
        row_count=scenario.row_count,
        unexpected_count=scenario.unexpected_count,
        native_results=scenario.native_results,
    )
    return scenario
