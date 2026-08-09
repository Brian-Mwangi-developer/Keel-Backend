from typing import Literal

from pydantic import BaseModel

OwnershipType = Literal["data_owner", "technical_owner", "business_owner"]


class FlagUnsafeIn(BaseModel):
    note: str | None = None


class OwnerIn(BaseModel):
    owner_urn: str
    ownership_type: OwnershipType = "data_owner"


class ActionResult(BaseModel):
    urn: str
    action: str
    ok: bool
