from pydantic import BaseModel


class SourceOut(BaseModel):
    platform: str
    asset_count: int
    kinds: list[str]


class ConnectSourceIn(BaseModel):
    platform: str
    name: str  # e.g. "mydb.public.orders"
    description: str | None = None
    owner_urn: str | None = None
    upstream_urns: list[str] | None = None  # wire it into an existing pipeline immediately, if given


class ConnectSourceOut(BaseModel):
    urn: str
