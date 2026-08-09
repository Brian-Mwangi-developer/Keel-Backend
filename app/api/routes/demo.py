"""
Demo convenience routes -- explicitly NOT "real" product surface (see the
plan's Phase 4 notes). POST /demo/reset exists because live testing and a
live demo share the same DataHub instance: every flag, injected failure,
and open incident from a prior run/test session is still sitting there
the next time someone opens the app. This restores a clean baseline
on demand rather than requiring a fresh DataHub instance before every
demo.
"""
from fastapi import APIRouter, Query

from app import state
from app.agent.orchestrator import resolve_pending
from app.agent.pending_store import list_pending_ids
from app.config import DEFAULT_MAX_HOPS, DEFAULT_PIPELINE_ROOT_URN
from app.datahub.mutations import get_flag_history, report_assertion_result, set_deprecation
from app.datahub.validity import get_assertions_for_asset
from app.trust.adapter import build_graph

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/reset")
def reset_demo(
    root_urn: str = Query(DEFAULT_PIPELINE_ROOT_URN),
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
) -> dict:
    """Restores a clean baseline for this pipeline:
      1. Unflags any asset currently flagged unsafe (closes the flag-history entry).
      2. Re-reports a PASSING result for any currently-failing assertion --
         DataHub Core only ever shows the latest self-reported result, so
         this is the same mechanism a real fix would use to clear a check,
         just applied uniformly rather than requiring you to know which
         specific value would have passed.
      3. Denies any incidents still pending human approval (the DENY path,
         not silent deletion -- it's a real, audited decision, just one
         made by the reset rather than a person, and it writes nothing to
         DataHub since deny never applies an action).
      4. Clears this process's local trust-index history/movers and
         incident log, so the Overview page's chart and 'recent incidents'
         start from a clean slate too.
    Does NOT touch DataHub's durable incident-memory structured property --
    what the agent has learned survives a reset, on purpose.
    """
    graph, rules, entities = build_graph([root_urn], max_hops=max_hops)

    unflagged: list[str] = []
    for urn in graph:
        history = get_flag_history(urn)
        if any(h.get("event") == "flagged" and not h.get("resolved") for h in history):
            set_deprecation(urn, deprecated=False, note="Cleared by demo reset.")
            unflagged.append(urn)

    repassed: list[str] = []
    for urn in graph:
        for s in get_assertions_for_asset(urn):
            if s.has_run and not s.passing:
                report_assertion_result(
                    assertion_urn=s.id,
                    dataset_urn=urn,
                    passed=True,
                    row_count=s.row_count or 1,
                    unexpected_count=0,
                    native_results={"reset": "true"},
                )
                repassed.append(s.id)

    denied: list[str] = []
    for incident_id in list_pending_ids():
        result = resolve_pending(incident_id, approved=False, approver="demo-reset")
        if "error" not in result:
            denied.append(incident_id)

    state.reset(root_urn)
    state.clear_incidents()

    return {
        "root_urn": root_urn,
        "unflagged": unflagged,
        "assertions_repassed": repassed,
        "incidents_denied": denied,
    }
