"""
Phase 0: creates Keel's own structured properties (io.acryl.keel.trustScore,
io.acryl.keel.incidentPatterns) in DataHub, once. Idempotent — StructuredProperties.create
upserts, so re-running this is safe.

Usage:
    python -m scripts.register_keel_structured_properties
"""
import sys
from pathlib import Path

from datahub.api.entities.structuredproperties.structuredproperties import (
    StructuredProperties,
)

from app.config import (
    STRUCTURED_PROP_FLAG_HISTORY,
    STRUCTURED_PROP_INCIDENT_PATTERNS,
    STRUCTURED_PROP_TRUST_SCORE,
)
from app.datahub.client import get_graph

YAML_PATH = Path(__file__).parent / "keel_structured_properties.yaml"


def main() -> int:
    graph = get_graph()
    print(f"Applying {YAML_PATH}...")
    StructuredProperties.create(str(YAML_PATH), graph)

    print("\nVerifying...")
    for prop_id in (STRUCTURED_PROP_TRUST_SCORE, STRUCTURED_PROP_INCIDENT_PATTERNS, STRUCTURED_PROP_FLAG_HISTORY):
        urn = f"urn:li:structuredProperty:{prop_id}"
        prop = StructuredProperties.from_datahub(graph, urn)
        print(f"  OK: {urn}  (type={prop.type}, cardinality={prop.cardinality})")

    return 0


if __name__ == "__main__":
    sys.exit(main())
