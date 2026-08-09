from pydantic import BaseModel

from app.trust.engine import Verdict


class HistoryPointOut(BaseModel):
    t: float  # unix seconds
    v: int


class MoverOut(BaseModel):
    urn: str
    name: str
    current: int
    previous: int | None
    delta: int | None  # None on the very first observation -- nothing to compare against yet


class PipelineOverviewOut(BaseModel):
    root_urn: str
    pipeline_trust_index: int
    band: str
    verdict: Verdict
    history: list[HistoryPointOut]
    asset_count: int
    healthy_count: int
    warn_count: int
    bad_count: int
    movers: list[MoverOut]
