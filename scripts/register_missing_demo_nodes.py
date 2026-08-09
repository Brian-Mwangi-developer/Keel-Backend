"""
Completes the ride-hailing pipeline's live registration so the full IDEA.md
§6 narrative arc is a live-computed fact, not a fixture claim (see the
plan's "Demo data strategy" section). Live-verified before this script
existed: only the Kafka topic + 2 Postgres/"snowflake" tables were fully
registered; exec_revenue_daily and surge_predictor_v3 had only their key
aspect, and rider_profiles didn't exist at all. Idempotent -- re-running is
safe, every emit here is an upsert.

Registers:
  1. exec_revenue_daily (Looker dashboard), downstream of
     dynamic_pricing_decisions via a real input_datasets lineage edge --
     this is what makes "blast radius reaches dashboards" a live-computed
     fact rather than a fixture claim.
  2. surge_predictor_v3 (mlflow ML model), owned/tagged/described. NOT
     lineage-connected to dynamic_pricing_decisions: DataHub's ML lineage
     model requires an intermediary training DataJob with proper
     inlets/outlets, which is out of scope for a hackathon demo script --
     documented here rather than silently faked. The dashboard edge above
     is what carries the "blast radius reaches consumer-facing surfaces"
     proof point; this entity mainly demonstrates that Keel scores non-
     dataset entity types too (own hygiene only, no upstream cap).
  3. rider_profiles (Snowflake table), deliberately UNOWNED and with no
     lineage edges -- demonstrates IDEA.md §6's "distinguishes incident
     damage from chronic neglect": a low score for a reason unrelated to
     any incident.
  4. trips_raw (S3 table), a SECOND upstream of driver_surge_features
     alongside the Kafka event stream -- this is what makes the lineage
     constellation an actual branching graph (matching the keel-ui
     reference mockup) rather than a single linear chain, and is the live
     "an unaffected parallel branch stays green" proof point from IDEA.md
     §6 step 4.
  5. Tags the ride-hailing pipeline's real, already-failing assertion
     (trust-layer-demand-index-range-check) with Keel's critical-severity
     tag, so app/datahub/validity.py's severity-tag convention classifies
     it correctly and the demo's validity_gate actually zeroes out (a
     failing critical check should collapse validity to 0, not just
     partially reduce it -- see app/trust/engine.py's _validity_of).

Usage:
    python -m scripts.register_missing_demo_nodes
"""
import sys

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.graph.client import DataHubGraph
from datahub.metadata.schema_classes import GlobalTagsClass, TagAssociationClass
from datahub.metadata.urns import CorpGroupUrn, DatasetUrn, TagUrn
from datahub.sdk import DataHubClient
from datahub.sdk.dashboard import Dashboard
from datahub.sdk.dataset import Dataset
from datahub.sdk.mlmodel import MLModel

from app.config import TAG_SEVERITY_CRITICAL
from app.datahub.client import get_graph, get_sdk_client


def _tag_urns(*names: str) -> list[str]:
    return [str(TagUrn(n)) for n in names]


PRICING_DECISIONS_URN = "urn:li:dataset:(urn:li:dataPlatform:snowflake,trust_layer_db.public.dynamic_pricing_decisions,PROD)"
DEMAND_INDEX_ASSERTION_URN = "urn:li:assertion:trust-layer-demand-index-range-check"

DATA_ENGINEERING = str(CorpGroupUrn("data-engineering"))
ANALYTICS = str(CorpGroupUrn("analytics"))
ML_PLATFORM = str(CorpGroupUrn("ml-platform"))


def register_exec_revenue_daily(client: DataHubClient) -> None:
    print("Registering: exec_revenue_daily (Looker dashboard)...")
    dashboard = Dashboard(
        name="exec_revenue_daily",
        platform="looker",
        display_name="exec_revenue_daily",
        description=(
            "Executive daily revenue dashboard. Reads directly from "
            "dynamic_pricing_decisions -- if that table's trust score is "
            "capped, this dashboard inherits the cap."
        ),
        owners=[ANALYTICS],
        tags=_tag_urns("financial", "exec"),
        input_datasets=[DatasetUrn.from_string(PRICING_DECISIONS_URN)],
    )
    client.entities.upsert(dashboard)
    print(f"  registered + lineage: {dashboard.urn} <- {PRICING_DECISIONS_URN}")


def register_surge_predictor_v3(client: DataHubClient) -> None:
    print("Registering: surge_predictor_v3 (mlflow ML model)...")
    model = MLModel(
        id="surge_predictor_v3",
        platform="mlflow",
        env="PROD",
        name="surge_predictor_v3",
        description=(
            "Gradient-boosted regressor predicting per-driver surge "
            "multiplier from demand/supply signals. Not lineage-connected "
            "to the pricing pipeline in this registration -- DataHub's ML "
            "lineage needs an intermediary training DataJob, out of scope "
            "here. Scored on its own hygiene only."
        ),
        owners=[ML_PLATFORM],
        tags=_tag_urns("model"),
        hyper_params={"n_estimators": "250", "max_depth": "6", "learning_rate": "0.05"},
        training_metrics={"rmse": "0.083", "r2": "0.91", "training_rows": "1284000"},
    )
    client.entities.upsert(model)
    print(f"  registered: {model.urn}")


def register_rider_profiles(client: DataHubClient) -> None:
    print("Registering: rider_profiles (Snowflake table, deliberately unowned)...")
    dataset = Dataset(
        platform="snowflake",
        name="trust_layer_db.public.rider_profiles",
        display_name="rider_profiles",
        description=(
            "Rider profile data. Deliberately registered with NO owner and "
            "NO lineage edges -- demonstrates a low score caused by chronic "
            "neglect, not an incident."
        ),
        tags=_tag_urns("pii"),
        schema=[
            ("rider_id", "string"),
            ("full_name", "string"),
            ("phone_number", "string"),
            ("email", "string"),
            ("home_location", "string"),
            ("signup_ts", "timestamp"),
        ],
        # No owners= -- this is the point.
    )
    client.entities.upsert(dataset)
    print(f"  registered (unowned): {dataset.urn}")


def register_trips_raw(client: DataHubClient) -> None:
    print("Registering: trips_raw (S3 table, second upstream of driver_surge_features)...")
    dataset = Dataset(
        platform="s3",
        name="nyc-trips/raw",
        display_name="trips_raw",
        description=(
            "Raw historical trip records, batch-loaded. Second upstream of "
            "driver_surge_features alongside the live Kafka event stream -- "
            "stays green when only the Kafka side is broken, proving the "
            "cap is real lineage arithmetic, not a blanket alarm."
        ),
        owners=[DATA_ENGINEERING],
        schema=[("trip_id", "string"), ("driver_id", "string"), ("pickup_ts", "timestamp"), ("dropoff_ts", "timestamp")],
    )
    client.entities.upsert(dataset)
    client.lineage.add_lineage(
        upstream=str(dataset.urn),
        downstream="urn:li:dataset:(urn:li:dataPlatform:snowflake,trust_layer_db.public.driver_surge_features,PROD)",
    )
    print(f"  registered + lineage: {dataset.urn} -> driver_surge_features")


def tag_demand_index_assertion_critical(graph: DataHubGraph) -> None:
    """The modern SDK's entities.get()/update() doesn't support the
    'assertion' entity type on DataHub Core (it's gated behind the paid
    acryl-datahub-cloud package) -- falls back to the low-level MCP emit,
    the same pattern hackathon/agent/owner_lookup.py already documented
    needing for a different unsupported-on-this-version gap."""
    print("Tagging trust-layer-demand-index-range-check as critical severity...")
    graph.emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=DEMAND_INDEX_ASSERTION_URN,
            aspect=GlobalTagsClass(tags=[TagAssociationClass(tag=TAG_SEVERITY_CRITICAL)]),
        )
    )
    print(f"  tagged: {DEMAND_INDEX_ASSERTION_URN} -> {TAG_SEVERITY_CRITICAL}")


def main() -> int:
    client = get_sdk_client()
    register_exec_revenue_daily(client)
    register_surge_predictor_v3(client)
    register_rider_profiles(client)
    register_trips_raw(client)
    tag_demand_index_assertion_critical(get_graph())
    print("\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
