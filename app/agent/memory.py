"""
Keel's own closed-loop incident memory -- read-modify-write access to the
io.acryl.keel.incidentPatterns structured property (registered by
scripts/register_keel_structured_properties.py; a separate namespace from
the hackathon exploration's io.acryl.incidentAgent.incidentPatterns, so the
two projects' writes never collide on the same entities).

Each pattern is a JSON-serialized string (structured properties only
support STRING/NUMBER values, not nested objects):
    {
        "incident_id": str,
        "symptom_signature": str,
        "failure_class": str,
        "root_cause_urn": str,
        "recommended_actions": list[str],
        "reasoning": str,
        "resolved_by": "human",  # always -- see app/agent/orchestrator.py
        "approved_by": str,
        "resolved_at": ISO8601 str,
    }
"""
from app.config import STRUCTURED_PROP_INCIDENT_PATTERNS
from app.datahub.structured_props import append_to_list_property, read_list_property


def get_incident_patterns(urn: str) -> list[dict]:
    return read_list_property(urn, STRUCTURED_PROP_INCIDENT_PATTERNS)


def append_incident_pattern(urn: str, new_pattern: dict) -> list[dict]:
    return append_to_list_property(urn, STRUCTURED_PROP_INCIDENT_PATTERNS, new_pattern)
