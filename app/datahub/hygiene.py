"""
Maps DataHub signals to the four 0..1 hygiene inputs the trust engine
weighs equally (app/trust/model.py's Weights: 25 each). Mirrors keel-ui's
own documented mapping (js/data.js's header comment / README table):

    freshness  <- operations (most recent successful write)
    stability  <- Timeline API (schema-change count over a trailing window)
    ownership  <- ownership aspect presence
    docs       <- description + glossary terms

Absence of a signal is treated as neutral/unknown, not as damage -- an
asset nobody has ever run a freshness check against shouldn't score worse
than one that's actively known to be stale, the same way the engine itself
treats "no rules attached" as full validity rather than zero (see
app/trust/engine.py's _validity_of).
"""
import time

from app.datahub.client import get_graph
from app.datahub.entities import EntitySummary
from app.trust.types import Hygiene

STALENESS_THRESHOLD_HOURS = 24.0
SCHEMA_CHURN_WINDOW_DAYS = 30
SCHEMA_CHURN_FLOOR_AT_CHANGES = 5  # this many schema changes in the window floors stability to 0

_OPERATIONS_QUERY = """
query GetOperations($urn: String!) {
  entity(urn: $urn) {
    ... on Dataset {
      operations(limit: 1) {
        lastUpdatedTimestamp
      }
    }
  }
}
"""

_TIMELINE_QUERY = """
query GetTimeline($urn: String!) {
  getTimeline(input: {urn: $urn, changeCategories: [TECHNICAL_SCHEMA]}) {
    changeTransactions {
      timestampMillis
    }
  }
}
"""


def freshness_from_operations(urn: str) -> float:
    try:
        result = get_graph().execute_graphql(_OPERATIONS_QUERY, variables={"urn": urn})
    except Exception:
        return 1.0  # unreachable signal -- don't penalize for our own query failure

    ops = ((result or {}).get("entity") or {}).get("operations") or []
    if not ops:
        return 1.0  # no operations ever reported for this asset -- unknown, not stale

    last_updated_ms = ops[0].get("lastUpdatedTimestamp")
    if not last_updated_ms:
        return 1.0

    hours_since = (time.time() * 1000 - last_updated_ms) / (1000 * 60 * 60)
    return max(0.0, min(1.0, 1 - hours_since / STALENESS_THRESHOLD_HOURS))


def stability_from_timeline(urn: str, window_days: int = SCHEMA_CHURN_WINDOW_DAYS) -> float:
    try:
        result = get_graph().execute_graphql(_TIMELINE_QUERY, variables={"urn": urn})
    except Exception:
        return 1.0

    transactions = ((result or {}).get("getTimeline") or {}).get("changeTransactions") or []
    if not transactions:
        return 1.0

    cutoff_ms = (time.time() - window_days * 24 * 60 * 60) * 1000
    recent_changes = sum(1 for t in transactions if (t.get("timestampMillis") or 0) >= cutoff_ms)

    return max(0.0, 1 - recent_changes / SCHEMA_CHURN_FLOOR_AT_CHANGES)


def ownership_score(entity: EntitySummary) -> float:
    """Binary for MVP, matching the keel-ui fixture's own semantics
    (rider_profiles: ownership 0.0 when unowned) -- a stretch refinement
    could weight by ownership type (DATAOWNER vs TECHNICAL_OWNER etc.)."""
    return 1.0 if entity.owners else 0.0


def docs_score(entity: EntitySummary) -> float:
    score = 0.0
    if entity.description:
        score += 0.6
    score += min(0.4, 0.2 * entity.glossary_term_count)
    return min(1.0, score)


def compute_hygiene(urn: str, entity: EntitySummary) -> Hygiene:
    if not entity.fully_registered:
        # A lineage-graph node with no real metadata (see
        # app/datahub/entities.py's ItemNotFoundError handling) has no
        # hygiene signal at all -- neutral defaults, not zeros, so an
        # under-registered demo node doesn't read as "actively unhealthy."
        return Hygiene(freshness=1.0, stability=1.0, ownership=0.0, docs=0.0)

    return Hygiene(
        freshness=freshness_from_operations(urn),
        stability=stability_from_timeline(urn),
        ownership=ownership_score(entity),
        docs=docs_score(entity),
    )
