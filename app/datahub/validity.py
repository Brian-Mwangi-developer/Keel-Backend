"""
Reads each asset's own DataHub assertions and partitions them into the
RuleInput shape the trust engine needs. Assertions have no native severity
field (confirmed against the live GraphQL schema) -- severity is read from
the tag convention in app/config.py (TAG_SEVERITY_CRITICAL/WARNING) instead,
which app/datahub/mutations.py writes when a rule is created via the API.
"""
from dataclasses import dataclass

from app.config import TAG_SEVERITY_CRITICAL, TAG_SEVERITY_WARNING
from app.datahub.client import get_graph
from app.trust.types import RuleInput

_ASSERTIONS_QUERY = """
query GetAssertions($urn: String!) {
  entity(urn: $urn) {
    ... on Dataset {
      assertions(start: 0, count: 50) {
        assertions {
          urn
          info {
            type
            description
            datasetAssertion { fields { path } }
          }
          tags { tags { tag { urn name } } }
          runEvents(status: COMPLETE, limit: 1) {
            total
            runEvents {
              timestampMillis
              result { type rowCount unexpectedCount }
            }
          }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class AssertionSummary:
    id: str  # assertion urn
    asset_urn: str
    column: str | None
    description: str | None
    severity: str  # "critical" | "warning"
    has_run: bool
    passing: bool | None  # None if has_run is False
    last_run_millis: int | None
    row_count: int | None
    unexpected_count: int | None


def _severity_from_tags(tags_field: dict | None) -> str:
    tag_urns = {t["tag"]["urn"] for t in ((tags_field or {}).get("tags") or [])}
    if TAG_SEVERITY_CRITICAL in tag_urns:
        return "critical"
    if TAG_SEVERITY_WARNING in tag_urns:
        return "warning"
    # No severity tag set yet (e.g. an assertion DataHub already had before
    # Keel started managing it) -- default to the less destructive
    # classification rather than silently zeroing an asset's validity.
    return "warning"


def get_assertions_for_asset(urn: str) -> list[AssertionSummary]:
    try:
        result = get_graph().execute_graphql(_ASSERTIONS_QUERY, variables={"urn": urn})
    except Exception:
        return []

    assertions = (((result or {}).get("entity") or {}).get("assertions") or {}).get("assertions") or []
    summaries = []
    for a in assertions:
        run_events = ((a.get("runEvents") or {}).get("runEvents")) or []
        latest = run_events[0] if run_events else None
        info = a.get("info") or {}
        fields = ((info.get("datasetAssertion") or {}).get("fields")) or []
        summaries.append(
            AssertionSummary(
                id=a["urn"],
                asset_urn=urn,
                column=fields[0]["path"] if fields else None,
                description=info.get("description"),
                severity=_severity_from_tags(a.get("tags")),
                has_run=latest is not None,
                passing=(latest["result"]["type"] == "SUCCESS") if latest else None,
                last_run_millis=latest["timestampMillis"] if latest else None,
                row_count=(latest["result"].get("rowCount") if latest else None),
                unexpected_count=(latest["result"].get("unexpectedCount") if latest else None),
            )
        )
    return summaries


def to_rule_inputs(summaries: list[AssertionSummary]) -> list[RuleInput]:
    """Only assertions that have actually run contribute to validity --
    'passing' is undefined for one that's never executed, and the engine's
    own convention (see app/trust/engine.py's _validity_of) is that no
    signal means no penalty, not an assumed failure."""
    return [
        RuleInput(id=s.id, asset_urn=s.asset_urn, severity=s.severity, passing=bool(s.passing))
        for s in summaries
        if s.has_run
    ]
