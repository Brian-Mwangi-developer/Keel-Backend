from fastapi import APIRouter, HTTPException

from app import state
from app.agent.orchestrator import investigate, mark_fixed, resolve_pending
from app.api.schemas.agent import ApproveIn, InvestigateIn
from app.config import DEFAULT_PIPELINE_ROOT_URN

router = APIRouter(prefix="/agent", tags=["agent"])


@router.post("/investigate")
def post_investigate(body: InvestigateIn) -> dict:
    """Triggers Keel's investigation agent: classifies the incident, hands
    it to the Qwen/MCP agent, and either auto-resolves (matched a prior
    pattern) or opens a pending approval."""
    result = investigate(
        trigger_urn=body.trigger_urn,
        pipeline_root_urn=body.pipeline_root_urn or DEFAULT_PIPELINE_ROOT_URN,
        max_hops=body.max_hops,
    )
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get("/incidents")
def list_incidents() -> list[dict]:
    return state.list_incidents()


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: str) -> dict:
    record = state.get_incident(incident_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"No incident found: {incident_id}")
    return record


@router.post("/incidents/{incident_id}/approve")
def approve_incident(incident_id: str, body: ApproveIn) -> dict:
    result = resolve_pending(incident_id, approved=True, approver=body.approver)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.post("/incidents/{incident_id}/deny")
def deny_incident(incident_id: str, body: ApproveIn) -> dict:
    result = resolve_pending(incident_id, approved=False, approver=body.approver)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.post("/incidents/{incident_id}/mark-fixed")
def mark_incident_fixed(incident_id: str, body: ApproveIn) -> dict:
    """Separate from approve/deny above -- approve only ever notifies (see
    orchestrator.resolve_pending()). This is the explicit, human-clicked
    action that actually clears the root cause in DataHub: unflags the
    deprecation if one is open, and re-passes the root-cause asset's
    currently-failing assertion(s), so the trust score genuinely recovers
    on the next read."""
    result = mark_fixed(incident_id, actor=body.approver)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result
