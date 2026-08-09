"""
Ties the whole agent chapter together: classify -> memory-aware LLM
investigation -> auto-resolve or escalate for human approval. This is the
function that makes "the agent does real work" concretely true -- everything
upstream of it (classify.py, llm_agent.py) only produces a verdict; this is
where the verdict becomes a DataHub write or a pending approval.
"""
import time
import uuid
from datetime import datetime, timezone

from app import state
from app.agent import actions
from app.agent.classify import IncidentGroup, build_incident_group
from app.agent.llm_agent import investigate_incident_sync
from app.agent.memory import append_incident_pattern
from app.agent.pending_store import delete_pending, get_pending, save_pending
from app.trust.adapter import build_graph
from app.trust.engine import compute_asset_scores


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def investigate(trigger_urn: str, pipeline_root_urn: str, max_hops: int = 5) -> dict:
    """Main entrypoint -- POST /agent/investigate calls this directly.
    Builds the live graph fresh (never trusts a stale snapshot for
    something about to write back to DataHub), classifies the incident,
    hands it to the LLM agent, and either auto-resolves or escalates."""
    graph, rules, entities = build_graph([pipeline_root_urn], max_hops=max_hops)
    if trigger_urn not in graph:
        return {"error": f"Asset not connected to pipeline root {pipeline_root_urn}: {trigger_urn}"}

    scores = compute_asset_scores(graph, rules)
    incident = build_incident_group(graph, rules, scores, trigger_urn)

    detected_at = time.time()
    incident_id = str(uuid.uuid4())

    record = {
        "incident_id": incident_id,
        "root_urn": incident.root_urn,
        "root_name": incident.root_name,
        "trigger_urn": incident.trigger_urn,
        "failure_class": incident.classification.failure_class,
        "symptom_signature": incident.classification.symptom_signature,
        "blast_radius": incident.blast_radius,
        "detected_at": detected_at,
        "detected_at_iso": _now_iso(),
        "status": "investigating",
    }
    state.log_incident(record)

    verdict = investigate_incident_sync(incident)
    record["reasoning"] = verdict["reasoning"]
    record["severity_assessment"] = verdict["severity_assessment"]

    if verdict["match_found"]:
        return _auto_resolve(incident, incident_id, verdict, detected_at)
    return _request_human_approval(incident, incident_id, verdict, detected_at)


def _auto_resolve(incident: IncidentGroup, incident_id: str, verdict: dict, detected_at: float) -> dict:
    """The LLM matched this to a prior resolved incident's failure class --
    apply the recommended actions immediately, no human wait."""
    target_urns = verdict["target_urns"] or [incident.root_urn]
    results = actions.apply_actions(
        verdict["recommended_actions"], target_urns, verdict["reasoning"], verdict.get("notify_team_name")
    )

    resolved_at = time.time()
    pattern = {
        "incident_id": incident_id,
        "symptom_signature": incident.classification.symptom_signature,
        "failure_class": incident.classification.failure_class,
        "root_cause_urn": incident.root_urn,
        "recommended_actions": verdict["recommended_actions"],
        "reasoning": verdict["reasoning"],
        "resolved_by": "agent",
        "resolved_at": _now_iso(),
    }
    append_incident_pattern(incident.root_urn, pattern)

    state.update_incident(
        incident_id,
        status="auto_resolved",
        resolved_by="agent",
        resolved_at=resolved_at,
        resolution_seconds=resolved_at - detected_at,
        actions=[r.__dict__ for r in results],
        matched_incident_id=verdict["matched_incident_id"],
    )

    return {
        "incident_id": incident_id,
        "status": "auto_resolved",
        "root_urn": incident.root_urn,
        "matched_incident_id": verdict["matched_incident_id"],
        "reasoning": verdict["reasoning"],
        "actions": [r.__dict__ for r in results],
        "detected_at": detected_at,
        "resolved_at": resolved_at,
        "resolution_seconds": resolved_at - detected_at,
    }


def _request_human_approval(incident: IncidentGroup, incident_id: str, verdict: dict, detected_at: float) -> dict:
    """No confident prior-pattern match -- stash context and wait."""
    context = {
        "incident_id": incident_id,
        "root_urn": incident.root_urn,
        "root_name": incident.root_name,
        "trigger_urn": incident.trigger_urn,
        "failure_class": incident.classification.failure_class,
        "symptom_signature": incident.classification.symptom_signature,
        "blast_radius": incident.blast_radius,
        "verdict": verdict,
        "detected_at": detected_at,
    }
    save_pending(incident_id, context)

    state.update_incident(incident_id, status="pending_human_approval")

    return {
        "incident_id": incident_id,
        "status": "pending_human_approval",
        "root_urn": incident.root_urn,
        "reasoning": verdict["reasoning"],
        "recommended_actions": verdict["recommended_actions"],
        "target_urns": verdict["target_urns"] or [incident.root_urn],
        "severity_assessment": verdict["severity_assessment"],
        "detected_at": detected_at,
    }


def resolve_pending(incident_id: str, approved: bool, approver: str = "unknown") -> dict:
    """Called by POST /agent/incidents/{id}/approve|deny."""
    context = get_pending(incident_id)
    if context is None:
        return {"error": f"No pending incident found for id={incident_id} (expired or already resolved)."}

    if not approved:
        delete_pending(incident_id)
        state.update_incident(incident_id, status="denied", denied_by=approver)
        return {"incident_id": incident_id, "status": "denied", "approver": approver}

    verdict = context["verdict"]
    target_urns = verdict["target_urns"] or [context["root_urn"]]
    results = actions.apply_actions(
        verdict["recommended_actions"], target_urns, verdict["reasoning"], verdict.get("notify_team_name")
    )

    resolved_at = time.time()
    pattern = {
        "incident_id": incident_id,
        "symptom_signature": context["symptom_signature"],
        "failure_class": context["failure_class"],
        "root_cause_urn": context["root_urn"],
        "recommended_actions": verdict["recommended_actions"],
        "reasoning": verdict["reasoning"],
        "resolved_by": "human",
        "approved_by": approver,
        "resolved_at": _now_iso(),
    }
    append_incident_pattern(context["root_urn"], pattern)
    delete_pending(incident_id)

    state.update_incident(
        incident_id,
        status="resolved",
        resolved_by="human",
        approved_by=approver,
        resolved_at=resolved_at,
        resolution_seconds=resolved_at - context["detected_at"],
        actions=[r.__dict__ for r in results],
    )

    return {
        "incident_id": incident_id,
        "status": "resolved",
        "approver": approver,
        "actions": [r.__dict__ for r in results],
        "detected_at": context["detected_at"],
        "resolved_at": resolved_at,
        "resolution_seconds": resolved_at - context["detected_at"],
    }
