from typing import Literal

from pydantic import BaseModel

SelectorType = Literal["domain", "tag"]
Severity = Literal["low", "medium", "high"]


class SeverityRuleIn(BaseModel):
    selector_type: SelectorType
    selector_value: str
    floor_severity: Severity
    label: str | None = None


class SeverityRuleOut(BaseModel):
    id: str
    selector_type: SelectorType
    selector_value: str
    floor_severity: Severity
    label: str | None
