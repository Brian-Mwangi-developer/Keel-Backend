from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from app.agent import severity_policy
from app.api.schemas.severity_policy import SeverityRuleIn, SeverityRuleOut

router = APIRouter(prefix="/severity-policy", tags=["severity-policy"])


@router.get("", response_model=list[SeverityRuleOut])
def list_severity_rules() -> list[SeverityRuleOut]:
    return [SeverityRuleOut(**asdict(r)) for r in severity_policy.list_rules()]


@router.post("", response_model=SeverityRuleOut, status_code=201)
def create_severity_rule(body: SeverityRuleIn) -> SeverityRuleOut:
    """Lets an org owner declare a sector/department (domain) or
    classification (tag) as always at least a given severity -- the
    investigation agent's severity_assessment can never go below this
    floor for a matching asset (see app/agent/llm_agent.py)."""
    rule = severity_policy.add_rule(body.selector_type, body.selector_value, body.floor_severity, body.label)
    return SeverityRuleOut(**asdict(rule))


@router.delete("/{rule_id}", status_code=204)
def delete_severity_rule(rule_id: str) -> None:
    severity_policy.remove_rule(rule_id)
