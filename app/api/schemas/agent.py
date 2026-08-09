from pydantic import BaseModel


class InvestigateIn(BaseModel):
    trigger_urn: str
    pipeline_root_urn: str | None = None  # defaults to DEFAULT_PIPELINE_ROOT_URN
    max_hops: int = 5


class ApproveIn(BaseModel):
    approver: str = "unknown"
