"""
Ties the agent chapter together: classify -> memory-aware LLM investigation
-> human approval -> apply. This is the function that makes "the agent does
real work" concretely true -- but "real work" means grounded investigation
and a well-reasoned recommendation, never autonomous resolution. Every
investigation this module runs ends in a pending approval; the ONLY code
path that ever calls app/agent/actions.py's apply_actions() is
resolve_pending(), and that only runs after a human has explicitly
approved.
"""
import time
import uuid
from datetime import datetime, timezone

from app import state
from app.agent import actions, severity_policy
from app.agent.classify import IncidentGroup, build_incident_group
from app.agent.llm_agent import investigate_incident_sync
from app.agent.memory import append_incident_pattern, get_incident_patterns
from app.agent.pending_store import delete_pending, get_pending, save_pending
from app.datahub.mutations import get_flag_history, report_assertion_result, set_deprecation
from app.datahub.validity import get_assertions_for_asset
from app.datahub.entities import get_entity_summary
from app.trust.adapter import build_graph
from app.trust.engine import compute_asset_scores


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def investigate(trigger_urn: str, pipeline_root_urn: str, max_hops: int = 5) -> dict:
    """Main entrypoint -- POST /agent/investigate calls this directly.
    Builds the live graph fresh, classifies the incident, hands it to the
    LLM agent for a grounded recommendation, and always opens a pending
    approval -- never applies anything itself."""
    graph, rules, entities = build_graph([pipeline_root_urn], max_hops=max_hops)
    if trigger_urn not in graph:
        return {"error": f"Asset not connected to pipeline root {pipeline_root_urn}: {trigger_urn}"}

    scores = compute_asset_scores(graph, rules)
    incident = build_incident_group(graph, rules, scores, trigger_urn)

    # System-aware severity: an org owner's configured policy (sectors/
    # departments -> severity floor) grounds the agent's assessment instead
    # of leaving it purely to the model's judgment (see
    # app/agent/severity_policy.py).
    root_entity = entities.get(incident.root_urn) or get_entity_summary(incident.root_urn)
    policy_floor, matching_rules = severity_policy.floor_for(root_entity.domain, root_entity.tags)
    policy_note = severity_policy.describe(matching_rules)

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
        "policy_floor": policy_floor,
        "policy_note": policy_note,
        "detected_at": detected_at,
        "detected_at_iso": _now_iso(),
        "status": "investigating",
    }
    state.log_incident(record)
    state.log_event(
        kind="investigating",
        urn=incident.root_urn,
        label=incident.root_name,
        detail=incident.classification.failure_class.replace("_", " "),
    )

    verdict = investigate_incident_sync(incident, policy_floor=policy_floor, policy_note=policy_note)
    record["reasoning"] = verdict["reasoning"]
    record["severity_assessment"] = verdict["severity_assessment"]

    return _open_for_approval(incident, incident_id, verdict, detected_at, policy_floor, policy_note)


def _open_for_approval(
    incident: IncidentGroup,
    incident_id: str,
    verdict: dict,
    detected_at: float,
    policy_floor: str | None,
    policy_note: str,
) -> dict:
    """Stashes the recommendation and waits for a human. If the agent found
    a matching prior incident, that pattern's full record is looked up and
    attached as reference material -- it speeds up the human's decision,
    it does not substitute for it."""
    matched_pattern = None
    if verdict["matched_incident_id"]:
        for pattern in get_incident_patterns(incident.root_urn):
            if pattern.get("incident_id") == verdict["matched_incident_id"]:
                matched_pattern = pattern
                break

    context = {
        "incident_id": incident_id,
        "root_urn": incident.root_urn,
        "root_name": incident.root_name,
        "trigger_urn": incident.trigger_urn,
        "failure_class": incident.classification.failure_class,
        "symptom_signature": incident.classification.symptom_signature,
        "blast_radius": incident.blast_radius,
        "verdict": verdict,
        "matched_pattern": matched_pattern,
        "policy_floor": policy_floor,
        "policy_note": policy_note,
        "detected_at": detected_at,
    }
    save_pending(incident_id, context)

    # Persisted onto the incident record itself (not just the Redis pending
    # store) so GET /agent/incidents/{id} still has enough to render an
    # approve/deny UI after a page refresh, not only in the immediate
    # response to POST /agent/investigate.
    state.update_incident(
        incident_id,
        status="pending_human_approval",
        recommended_actions=verdict["recommended_actions"],
        target_urns=verdict["target_urns"] or [incident.root_urn],
        matched_incident_id=verdict["matched_incident_id"],
        matched_pattern=matched_pattern,
        notify_team_name=verdict.get("notify_team_name"),
    )

    return {
        "incident_id": incident_id,
        "status": "pending_human_approval",
        "root_urn": incident.root_urn,
        "reasoning": verdict["reasoning"],
        "recommended_actions": verdict["recommended_actions"],
        "target_urns": verdict["target_urns"] or [incident.root_urn],
        "severity_assessment": verdict["severity_assessment"],
        "matched_incident_id": verdict["matched_incident_id"],
        "matched_pattern": matched_pattern,
        "policy_floor": policy_floor,
        "detected_at": detected_at,
    }


def resolve_pending(incident_id: str, approved: bool, approver: str = "unknown") -> dict:
    """Called by POST /agent/incidents/{id}/approve|deny. The ONLY place
    apply_actions() is ever called -- always downstream of a human's
    explicit decision, never the agent's own."""
    context = get_pending(incident_id)
    if context is None:
        return {"error": f"No pending incident found for id={incident_id} (expired or already resolved)."}

    if not approved:
        delete_pending(incident_id)
        state.update_incident(incident_id, status="denied", denied_by=approver)
        state.log_event(
            kind="denied",
            urn=context["root_urn"],
            label=context["root_name"],
            detail=f"denied by {approver}",
        )
        return {"incident_id": incident_id, "status": "denied", "approver": approver}

    verdict = context["verdict"]
    target_urns = verdict["target_urns"] or [context["root_urn"]]
    results = actions.apply_actions(
        verdict["recommended_actions"],
        target_urns,
        verdict["reasoning"],
        verdict.get("notify_team_name"),
        related_incident_id=incident_id,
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
    # "resolved" here means the human approved the agent's recommendation
    # and those notify/flag actions were applied -- it does NOT mean the
    # underlying data problem is fixed (this route never touches the
    # failing assertion or the deprecation flag; see
    # POST /agent/incidents/{id}/mark-fixed for that, a separate explicit
    # human action). The feed line has to say that honestly instead of
    # claiming a recovery that hasn't happened yet.
    sent = ", ".join(sorted({r.action.replace("_", " ") for r in results if r.applied})) or "no actions"
    state.log_event(
        kind="resolved",
        urn=context["root_urn"],
        label=context["root_name"],
        detail=f"approved by {approver} · {sent} sent · not yet fixed",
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


def mark_fixed(incident_id: str, actor: str = "unknown") -> dict:
    """Called by POST /agent/incidents/{id}/mark-fixed -- a SEPARATE,
    explicit human action from approve/deny above. approve only ever
    notifies (see resolve_pending()); this is the one place that actually
    clears the incident's root cause in DataHub: unflags the deprecation
    (if it's currently flagged) and re-reports a PASSING result for every
    currently-failing assertion on the root-cause asset, so the trust score
    genuinely recovers on the next read instead of the UI just claiming it
    did. Still not autonomous -- this only runs because a human clicked it,
    same as approve/deny; the agent itself never calls this.

    Works on an incident in ANY status (pending, resolved, even denied) as
    long as it's on record -- state.get_incident(), not the ephemeral
    pending store, since by the time someone is ready to mark something
    fixed the notify step may already be long done and pending_store may
    have expired."""
    record = state.get_incident(incident_id)
    if record is None:
        return {"error": f"No incident found for id={incident_id}"}

    urn = record["root_urn"]

    unflagged = False
    history = get_flag_history(urn)
    if any(h.get("event") == "flagged" and not h.get("resolved") for h in history):
        set_deprecation(urn, deprecated=False, note=f"Marked fixed by {actor}.", related_incident_id=incident_id)
        unflagged = True

    repassed: list[str] = []
    for s in get_assertions_for_asset(urn):
        if s.has_run and not s.passing:
            report_assertion_result(
                assertion_urn=s.id,
                dataset_urn=urn,
                passed=True,
                row_count=s.row_count or 1,
                unexpected_count=0,
                native_results={"marked_fixed_by": actor},
            )
            repassed.append(s.id)

    fixed_at = time.time()
    state.update_incident(
        incident_id,
        status="fixed",
        fixed_by=actor,
        fixed_at=fixed_at,
        unflagged=unflagged,
        assertions_repassed=repassed,
    )
    detail_bits = []
    if unflagged:
        detail_bits.append("unflagged")
    if repassed:
        detail_bits.append(f"{len(repassed)} check(s) re-passed")
    detail = f"marked fixed by {actor} · {', '.join(detail_bits) if detail_bits else 'no open flag or failing check found'} · trust recovering upstream-first"
    state.log_event(kind="resolved", urn=urn, label=record.get("root_name", urn), detail=detail)

    return {
        "incident_id": incident_id,
        "status": "fixed",
        "actor": actor,
        "unflagged": unflagged,
        "assertions_repassed": repassed,
        "fixed_at": fixed_at,
    }
