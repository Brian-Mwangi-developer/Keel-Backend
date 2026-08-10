"""
Registers the 3 departments used by the multi-department Slack demo as real
DataHub Domain entities (Engineering, Marketing, Sales), and assigns every
core asset in the ride-hailing pipeline to Engineering -- none of them have
a domain set by default (confirmed live via GET /assets before this script
existed), which meant "Notify departments" had nobody to resolve for them.
Marketing/Sales are notified as "interested consumers" of this pipeline for
the demo (see app/notifications/department_routing.py's interested_consumers
store), not via a domain assignment or a fake lineage edge -- there's no
real downstream asset to build for them, and the point of this script is
department routing, not a new lineage story.

Idempotent -- every emit here is an upsert; re-running is safe.

Usage:
    python -m scripts.register_demo_domains
"""
import sys

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import DomainPropertiesClass
from datahub.metadata.urns import DomainUrn
from datahub.sdk import DataHubClient

from app.datahub.client import get_graph, get_sdk_client

ENGINEERING = str(DomainUrn("engineering"))
MARKETING = str(DomainUrn("marketing"))
SALES = str(DomainUrn("sales"))

# Every core asset in the ride-hailing pipeline -- Dataset and Dashboard
# entities alike; both support domain assignment the same way.
ENGINEERING_ASSETS = [
    "urn:li:dataset:(urn:li:dataPlatform:kafka,trust-layer.driver-location-events,PROD)",
    "urn:li:dataset:(urn:li:dataPlatform:s3,nyc-trips/raw,PROD)",
    "urn:li:dataset:(urn:li:dataPlatform:snowflake,trust_layer_db.public.driver_surge_features,PROD)",
    "urn:li:dataset:(urn:li:dataPlatform:snowflake,trust_layer_db.public.dynamic_pricing_decisions,PROD)",
    "urn:li:dashboard:(looker,exec_revenue_daily)",
]

DOMAINS = [
    (ENGINEERING, "Engineering", "Owns the pipeline's core ingestion and transform tables."),
    (MARKETING, "Marketing", "Downstream consumer of pricing/revenue signals for campaign work."),
    (SALES, "Sales", "Downstream consumer of pricing/revenue signals for account work."),
]


def register_domains(graph) -> None:
    for urn, name, description in DOMAINS:
        print(f"Registering domain: {name} ({urn})...")
        graph.emit_mcp(
            MetadataChangeProposalWrapper(
                entityUrn=urn,
                aspect=DomainPropertiesClass(name=name, description=description),
            )
        )
    print("  done.")


def assign_engineering_domain(client: DataHubClient) -> None:
    for urn in ENGINEERING_ASSETS:
        print(f"Assigning domain=Engineering to {urn}...")
        entity = client.entities.get(urn)
        entity.set_domain(ENGINEERING)
        client.entities.upsert(entity)
    print("  done.")


def main() -> int:
    graph = get_graph()
    client = get_sdk_client()
    register_domains(graph)
    assign_engineering_domain(client)
    print("\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
