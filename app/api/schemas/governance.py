from typing import Literal

from pydantic import BaseModel

OwnershipType = Literal["data_owner", "technical_owner", "business_owner"]


class FlagUnsafeIn(BaseModel):
    note: str | None = None
    related_incident_id: str | None = None


class FlagHistoryEntryOut(BaseModel):
    event: str  # "flagged" | "unflagged"
    at: str
    note: str | None = None
    actor: str | None = None
    related_incident_id: str | None = None
    resolved: bool | None = None
    resolved_at: str | None = None
    resolved_note: str | None = None


class OwnerIn(BaseModel):
    owner_urn: str
    ownership_type: OwnershipType = "data_owner"


class ActionResult(BaseModel):
    urn: str
    action: str
    ok: bool


class NotifyOwnersIn(BaseModel):
    reason: str | None = None


class NotifyOwnersOut(BaseModel):
    sent: bool
    channel: str | None
    reason: str | None
    owners: list[str]
