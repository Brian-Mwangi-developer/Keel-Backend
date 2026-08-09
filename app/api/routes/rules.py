from fastapi import APIRouter, Query

from app.agent.rule_drafting import draft_rule_sync
from app.api.schemas.rules import RuleCreateIn, RuleDraftIn, RuleDraftOut, RuleOut, RuleUpdateIn
from app.datahub.mutations import RuleSpec, create_or_update_rule, delete_rule, set_rule_severity
from app.datahub.validity import get_assertions_for_asset

router = APIRouter(prefix="/rules", tags=["rules"])


def _rule_out(s) -> RuleOut:
    return RuleOut(
        id=s.id,
        asset_urn=s.asset_urn,
        column=s.column,
        description=s.description,
        severity=s.severity,
        has_run=s.has_run,
        passing=s.passing,
        last_run_millis=s.last_run_millis,
        row_count=s.row_count,
        unexpected_count=s.unexpected_count,
        native_results=s.native_results,
    )


@router.get("", response_model=list[RuleOut])
def list_rules(asset_urn: str = Query(..., description="Asset URN to list quality rules for")) -> list[RuleOut]:
    return [_rule_out(s) for s in get_assertions_for_asset(asset_urn)]


@router.post("", response_model=RuleOut, status_code=201)
def create_rule(body: RuleCreateIn) -> RuleOut:
    """Creates a DataHub assertion -- IDEA.md §5.5: 'create... a quality
    rule and watch the pipeline re-score.' The rule starts with no runEvent
    (has_run=False) until something self-reports a result against it -- see
    POST /demo/inject-bad-event (Phase 4) for the demo's own self-reporter.

    Deliberately does NOT re-query DataHub's assertions field to build the
    response: that field is backed by the search/graph index, which has a
    brief propagation lag after a write (confirmed live -- a freshly
    created assertion isn't always visible via GetAssertions on the very
    next call). Building the response straight from what we just wrote
    avoids a flaky false-negative on an operation that actually succeeded."""
    spec = RuleSpec(
        asset_urn=body.asset_urn,
        column=body.column,
        operator=body.operator,
        value=body.value,
        min_value=body.min_value,
        max_value=body.max_value,
        severity=body.severity,
        description=body.description,
    )
    urn = create_or_update_rule(spec)
    return RuleOut(
        id=urn,
        asset_urn=body.asset_urn,
        column=body.column,
        description=body.description,
        severity=body.severity,
        has_run=False,
        passing=None,
        last_run_millis=None,
        row_count=None,
        unexpected_count=None,
    )


@router.post("/draft", response_model=RuleDraftOut)
def draft_rule(body: RuleDraftIn) -> RuleDraftOut:
    """Natural-language rule authoring: describe the rule in plain English,
    get back a structured draft grounded in the asset's real schema. Never
    creates anything -- review/edit the draft, then POST it to /rules
    yourself to actually register it."""
    draft = draft_rule_sync(body.asset_urn, body.description)
    return RuleDraftOut(**draft)


@router.patch("/{rule_id}", response_model=dict)
def update_rule(rule_id: str, body: RuleUpdateIn) -> dict:
    """MVP scope: severity is the one field routinely re-edited from the UI
    (IDEA.md §5.5's 'edit a quality rule'). Changing the operator/value of
    an existing assertion mid-flight is deliberately out of scope -- that's
    closer to defining a new rule than editing one."""
    if body.severity is not None:
        set_rule_severity(rule_id, body.severity)
    return {"id": rule_id, "updated": True}


@router.delete("/{rule_id}", status_code=204)
def remove_rule(rule_id: str) -> None:
    delete_rule(rule_id)
