"""
Keel's own closed-loop incident memory -- read-modify-write access to the
io.acryl.keel.incidentPatterns structured property (registered by
scripts/register_keel_structured_properties.py;

IMPORTANT (verified against this exact DataHub version by the prior
exploration, and not worth re-discovering the hard way): DataHub's
structured-property write OVERWRITES the entire value list -- it does not
append. Every write here reads the CURRENT list, adds to it in Python, and
writes the FULL merged list back.

Each pattern is a JSON-serialized string (structured properties only
support STRING/NUMBER values, not nested objects):
    {
        "incident_id": str,
        "symptom_signature": str,
        "failure_class": str,
        "root_cause_urn": str,
        "recommended_actions": list[str],
        "reasoning": str,
        "resolved_by": "human" | "agent",
        "resolved_at": ISO8601 str,
    }
"""
import json

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import (
    StructuredPropertiesClass,
    StructuredPropertyValueAssignmentClass,
)

from app.config import STRUCTURED_PROP_INCIDENT_PATTERNS
from app.datahub.client import get_graph, get_sdk_client

PROPERTY_URN = f"urn:li:structuredProperty:{STRUCTURED_PROP_INCIDENT_PATTERNS}"


def get_incident_patterns(urn: str) -> list[dict]:
    client = get_sdk_client()
    entity = client.entities.get(urn)

    for prop in entity.structured_properties or []:
        if prop.propertyUrn == PROPERTY_URN:
            patterns = []
            for raw in prop.values:
                try:
                    patterns.append(json.loads(raw))
                except (json.JSONDecodeError, TypeError):
                    continue  # skip malformed entries rather than crash the agent
            return patterns
    return []


def append_incident_pattern(urn: str, new_pattern: dict) -> list[dict]:
    """Read-modify-write, per the overwrite gotcha above. Returns the
    merged list."""
    current = get_incident_patterns(urn)
    merged = current + [new_pattern]

    get_graph().emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=urn,
            aspect=StructuredPropertiesClass(
                properties=[
                    StructuredPropertyValueAssignmentClass(
                        propertyUrn=PROPERTY_URN,
                        values=[json.dumps(p) for p in merged],
                    )
                ],
            ),
        )
    )
    return merged
