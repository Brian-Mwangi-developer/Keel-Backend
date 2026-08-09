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


class UploadOut(BaseModel):
    urn: str
    platform: str
    name: str
    row_count: int
    columns: list[str]


# Row shapes are intentionally NOT a fixed pydantic model -- an uploaded
# file's columns are whatever the user's CSV/Parquet contained, so
# GET /sources/{urn}/rows returns raw dicts (each with a "_row_id" key)
# rather than a schema that can't know those columns in advance.


class EditCellIn(BaseModel):
    column: str
    value: str


class CheckResultOut(BaseModel):
    rule_id: str
    column: str | None
    operator: str
    value_checked: str | None
    passed: bool
    severity: str


class EditAndCheckOut(BaseModel):
    row: dict[str, str | int | None]  # includes the row's "_row_id" (int) alongside its string columns
    checks: list[CheckResultOut]
