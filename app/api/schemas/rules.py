from typing import Literal

from pydantic import BaseModel

Operator = Literal[
    "between", "greater_than", "greater_than_or_equal_to", "less_than",
    "less_than_or_equal_to", "equal_to", "not_equal_to", "not_null",
]
Severity = Literal["critical", "warning"]


class RuleCreateIn(BaseModel):
    asset_urn: str
    column: str | None = None
    operator: Operator
    value: str | None = None
    min_value: str | None = None
    max_value: str | None = None
    severity: Severity = "warning"
    description: str | None = None


class RuleUpdateIn(BaseModel):
    severity: Severity | None = None
    value: str | None = None
    min_value: str | None = None
    max_value: str | None = None


class RuleOut(BaseModel):
    id: str  # assertion urn
    asset_urn: str
    column: str | None
    description: str | None
    severity: Severity
    has_run: bool
    passing: bool | None
    last_run_millis: int | None
    row_count: int | None
    unexpected_count: int | None
    native_results: dict[str, str] = {}


class RuleDraftIn(BaseModel):
    asset_urn: str
    description: str  # e.g. "demand_index should never go above 1"


class RuleDraftOut(BaseModel):
    """Mirrors RuleCreateIn's shape -- a human reviews/edits this and POSTs
    it to /rules themselves; this endpoint never creates anything."""

    asset_urn: str
    column: str | None
    operator: str | None
    value: str | None
    min_value: str | None
    max_value: str | None
    severity: Severity
    description: str | None
    available_fields: list[str]
