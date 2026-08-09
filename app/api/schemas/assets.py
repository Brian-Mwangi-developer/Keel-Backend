from pydantic import BaseModel

from app.api.schemas.governance import FlagHistoryEntryOut
from app.api.schemas.rules import RuleOut
from app.trust.engine import Verdict


class AssetOut(BaseModel):
    urn: str
    name: str
    kind: str
    platform: str
    domain: str | None
    owners: list[str]
    tags: list[str]
    score: int
    band: str
    verdict: Verdict


class AssetDetailOut(AssetOut):
    upstream_urns: list[str]
    downstream_count: int
    fully_registered: bool


class HygienePartOut(BaseModel):
    key: str
    label: str
    max: float
    got: float


class FailedRuleOut(BaseModel):
    id: str
    severity: str


class UpstreamRefOut(BaseModel):
    urn: str
    name: str
    score: int


class RootCauseOut(BaseModel):
    urn: str
    name: str
    hops: int


class BreakdownOut(BaseModel):
    asset_urn: str
    parts: list[HygienePartOut]
    hygiene_total: float
    validity: float
    failed_rules: list[FailedRuleOut]
    own: float
    upstream: list[UpstreamRefOut]
    ceiling: float
    capped_by: UpstreamRefOut | None
    final: int
    verdict: Verdict
    root_cause: RootCauseOut | None


class LineageNodeOut(BaseModel):
    urn: str
    name: str
    kind: str
    platform: str
    score: int
    band: str
    verdict: Verdict


class LineageEdgeOut(BaseModel):
    from_urn: str
    to_urn: str


class LineageOut(BaseModel):
    nodes: list[LineageNodeOut]
    edges: list[LineageEdgeOut]


class BlastRadiusEntryOut(BaseModel):
    urn: str
    name: str
    kind: str
    platform: str
    score: int
    band: str
    verdict: Verdict
    owners: list[str]


class QuickViewOut(BaseModel):
    """Everything a quick-look drawer needs in one round trip -- asset
    header, breakdown, blast radius (with owners, so 'N owning teams
    affected' is answerable without N further calls), and rules."""

    asset: AssetDetailOut
    breakdown: BreakdownOut
    blast_radius: list[BlastRadiusEntryOut]
    rules: list[RuleOut]
    flag_history: list[FlagHistoryEntryOut]
