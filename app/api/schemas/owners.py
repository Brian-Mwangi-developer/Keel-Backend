from typing import Literal

from pydantic import BaseModel


class OwnerOut(BaseModel):
    urn: str
    display_name: str
    type: Literal["user", "group"]
    avatar_url: str | None
    description: str | None
    email: str | None = None
