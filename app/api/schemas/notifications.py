from pydantic import BaseModel


class DepartmentChannelIn(BaseModel):
    department: str
    domain_urn: str | None = None
    slack_channel_id: str


class DepartmentChannelOut(BaseModel):
    id: str
    department: str
    domain_urn: str | None
    slack_channel_id: str


class NotifyDepartmentResultOut(BaseModel):
    department: str
    sent: bool
    channel: str | None
    reason: str | None


class NotifyDepartmentsIn(BaseModel):
    reason: str | None = None


class NotifyDepartmentsOut(BaseModel):
    results: list[NotifyDepartmentResultOut]
