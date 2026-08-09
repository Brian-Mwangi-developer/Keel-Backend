"""
Generic read-modify-write helper for Keel's list-cardinality (MULTIPLE)
structured properties. DataHub's structured-property write OVERWRITES the
entire value list rather than appending (verified against this exact
version, by the prior exploration this pattern is ported from) -- every
write here reads the CURRENT list and writes the FULL list back.

Two consumers today: app/agent/memory.py (incident patterns) and
app/datahub/mutations.py (flag history) -- both are "keep an append-only
JSON log on an entity" in the same shape, so the read-modify-write logic
lives here once instead of twice.
"""
import json

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.metadata.schema_classes import (
    StructuredPropertiesClass,
    StructuredPropertyValueAssignmentClass,
)

from app.datahub.client import get_graph, get_sdk_client


def _property_urn(property_id: str) -> str:
    return f"urn:li:structuredProperty:{property_id}"


def read_list_property(urn: str, property_id: str) -> list[dict]:
    client = get_sdk_client()
    entity = client.entities.get(urn)
    property_urn = _property_urn(property_id)

    # Not every SDK entity class exposes structured_properties (confirmed
    # live: Dashboard doesn't, Dataset does) -- an entity type that can't
    # carry one has an empty list, not an error.
    for prop in getattr(entity, "structured_properties", None) or []:
        if prop.propertyUrn == property_urn:
            values = []
            for raw in prop.values:
                try:
                    values.append(json.loads(raw))
                except (json.JSONDecodeError, TypeError):
                    continue  # skip malformed entries rather than crash
            return values
    return []


def write_list_property(urn: str, property_id: str, entries: list[dict]) -> None:
    """Overwrites one property's value list -- use when the caller has
    already computed the complete merged state itself (e.g. mutations.py
    resolving an existing entry in place, not just appending).

    IMPORTANT, found the hard way: StructuredPropertiesClass is a SINGLE
    aspect holding EVERY structured property on the entity, not one aspect
    per property. Emitting it with only the target property present
    REPLACES THE WHOLE ASPECT -- confirmed live: writing flagHistory, then
    separately writing incidentPatterns (each including only itself in the
    properties list), silently wiped flagHistory out. Always read the
    entity's CURRENT full set first and write the full set back, with only
    the target property's values changed.
    """
    property_urn = _property_urn(property_id)
    client = get_sdk_client()
    entity = client.entities.get(urn)

    merged = {
        p.propertyUrn: list(p.values)
        for p in (getattr(entity, "structured_properties", None) or [])
        if p.propertyUrn != property_urn
    }
    merged[property_urn] = [json.dumps(e) for e in entries]

    get_graph().emit_mcp(
        MetadataChangeProposalWrapper(
            entityUrn=urn,
            aspect=StructuredPropertiesClass(
                properties=[
                    StructuredPropertyValueAssignmentClass(propertyUrn=purn, values=values)
                    for purn, values in merged.items()
                ],
            ),
        )
    )


def append_to_list_property(urn: str, property_id: str, entry: dict) -> list[dict]:
    merged = read_list_property(urn, property_id) + [entry]
    write_list_property(urn, property_id, merged)
    return merged
