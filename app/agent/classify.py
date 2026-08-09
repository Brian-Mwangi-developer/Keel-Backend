"""
Deterministic classification: given a triggering asset, resolves it to its
root cause (app/trust/engine.py's explain_root_cause) and decides WHICH of
Keel's failure classes actually explains the damage there. This mirrors the
reference incident-agent's split (a deterministic checker decides the
symptom; the LLM decides whether it matches a prior incident) -- generalized
from the reference's schema-drift-only case to all four ways an asset's own
health can be the reason a pipeline is unhealthy.

One incident is always filed against a ROOT cause, never against every
downstream asset it affects -- a single upstream break can push a dozen
assets below the warning band at once; grouping them here is what keeps
that from becoming an incident storm (see IncidentGroup.blast_radius).
"""
from dataclasses import dataclass

from app.trust.engine import explain_asset_score, explain_root_cause, get_downstream_assets
from app.trust.model import band_of
from app.trust.types import AssetNode, RuleInput

# Hygiene factors below this read as "actively degraded," not just
# imperfect -- keel-ui's own fixture data sits assets it considers healthy
# at 0.85-1.0 on every factor, so this floor is well below normal variance.
_HYGIENE_DEGRADED_THRESHOLD = 0.7


@dataclass(frozen=True)
class Classification:
    failure_class: str  # "validity_failure" | "freshness_collapse" | "schema_churn" | "ownership_loss"
    symptom_signature: str  # "{failure_class}:{detail}"
    detail: str


@dataclass(frozen=True)
class IncidentGroup:
    root_urn: str
    root_name: str
    trigger_urn: str  # the asset whose crossing/failure actually fired the trigger
    classification: Classification
    blast_radius: list[str]  # every currently-unhealthy asset downstream of root_urn


def classify_root_cause(
    graph: dict[str, AssetNode],
    rules: list[RuleInput],
    scores: dict[str, int],
    root_urn: str,
) -> Classification:
    """Looks at the root cause node's OWN breakdown (not anything
    upstream of it, by definition -- that's what makes it the root) and
    decides which failure class explains it."""
    bd = explain_asset_score(graph, rules, scores, root_urn)

    critical_failures = [r for r in bd.failed_rules if r.severity == "critical"]
    if critical_failures:
        rule = critical_failures[0]
        return Classification(
            failure_class="validity_failure",
            symptom_signature=f"validity_failure:critical_assertion_failed:{rule.id}",
            detail=f"Critical assertion {rule.id} is failing on {root_urn}.",
        )
    if bd.failed_rules:
        rule = bd.failed_rules[0]
        return Classification(
            failure_class="validity_failure",
            symptom_signature=f"validity_failure:assertion_failed:{rule.id}",
            detail=f"Assertion {rule.id} is failing on {root_urn}.",
        )

    node = graph[root_urn]
    if node.hygiene.ownership == 0:
        return Classification(
            failure_class="ownership_loss",
            symptom_signature=f"ownership_loss:unowned:{root_urn}",
            detail=f"{root_urn} has no accountable owner.",
        )
    if node.hygiene.stability < _HYGIENE_DEGRADED_THRESHOLD:
        return Classification(
            failure_class="schema_churn",
            symptom_signature=f"schema_churn:high_change_rate:{root_urn}",
            detail=f"{root_urn}'s schema has changed frequently in the trailing window.",
        )
    if node.hygiene.freshness < _HYGIENE_DEGRADED_THRESHOLD:
        return Classification(
            failure_class="freshness_collapse",
            symptom_signature=f"freshness_collapse:stale_beyond_threshold:{root_urn}",
            detail=f"{root_urn} hasn't reported a fresh update recently.",
        )

    # Defensive fallback -- shouldn't normally reach here, since
    # explain_root_cause only returns a node whose OWN health is what
    # governs its score, which implies something above must be depressed.
    return Classification(
        failure_class="validity_failure",
        symptom_signature=f"validity_failure:unspecified:{root_urn}",
        detail=f"{root_urn}'s own health is degraded for a reason Keel couldn't pin to a specific factor.",
    )


def build_incident_group(
    graph: dict[str, AssetNode],
    rules: list[RuleInput],
    scores: dict[str, int],
    trigger_urn: str,
) -> IncidentGroup:
    root_cause = explain_root_cause(graph, rules, scores, trigger_urn)
    classification = classify_root_cause(graph, rules, scores, root_cause.urn)

    downstream = get_downstream_assets(graph, root_cause.urn)
    blast_radius = [root_cause.urn] + [u for u in downstream if band_of(scores[u]) != "good"]

    return IncidentGroup(
        root_urn=root_cause.urn,
        root_name=graph[root_cause.urn].name,
        trigger_urn=trigger_urn,
        classification=classification,
        blast_radius=blast_radius,
    )
