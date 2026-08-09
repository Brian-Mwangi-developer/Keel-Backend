from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from app.api.routes._shared import load_pipeline
from app.api.schemas.sources import (
    CheckResultOut,
    ConnectSourceIn,
    ConnectSourceOut,
    EditAndCheckOut,
    EditCellIn,
    SourceOut,
    UploadOut,
)
from app.config import DEFAULT_MAX_HOPS, DEFAULT_PIPELINE_ROOT_URN
from app.datahub.mutations import register_dataset, register_dataset_with_schema
from app.uploads import check_runner, store
from app.uploads.schema_infer import infer_columns, read_table

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=list[SourceOut])
def list_sources(
    root_urn: str = Query(DEFAULT_PIPELINE_ROOT_URN),
    max_hops: int = Query(DEFAULT_MAX_HOPS, ge=1, le=10),
) -> list[SourceOut]:
    """Derives connected sources from the discovered asset graph rather
    than a separate fixture -- a 'source' here is any distinct platform
    Keel found while walking lineage, not a hand-configured list."""
    ctx = load_pipeline(root_urn, max_hops)
    by_platform: dict[str, list[str]] = {}
    for node in ctx.graph.values():
        by_platform.setdefault(node.platform, []).append(node.kind)
    return [
        SourceOut(platform=platform, asset_count=len(kinds), kinds=sorted(set(kinds)))
        for platform, kinds in by_platform.items()
    ]


@router.post("", response_model=ConnectSourceOut, status_code=201)
def connect_source(body: ConnectSourceIn) -> ConnectSourceOut:
    """IDEA.md §5/§6: 'Connect a dataset... one action demonstrates the
    entire ingestion path.' Generic across platforms -- nothing here is
    specific to any one pipeline."""
    urn = register_dataset(
        platform=body.platform,
        name=body.name,
        description=body.description,
        owner_urn=body.owner_urn,
        upstream_urns=body.upstream_urns,
    )
    return ConnectSourceOut(urn=urn)


@router.post("/upload", response_model=UploadOut, status_code=201)
async def upload_source(
    file: UploadFile = File(...),
    platform: str = Query("file", description="Platform label to register under, e.g. 'file', 's3'"),
    name: str | None = Query(None, description="Dataset name; defaults to the uploaded filename"),
    description: str | None = Query(None),
    owner_urn: str | None = Query(None),
) -> UploadOut:
    """Uploads a CSV/Parquet file: infers a REAL schema from its actual
    columns, registers a Dataset entity in DataHub with that schema (so it
    appears, scored, in the graph -- IDEA.md §6's 'connect a source' beat),
    and holds the row data in a local store so a specific row/field can be
    viewed and edited from the UI before triggering a check (see
    POST .../rows/{row_id}/edit-and-check) -- not a hardcoded injection."""
    raw = await file.read()
    try:
        df = read_table(raw, file.filename or "upload.csv")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not parse {file.filename}: {exc}")

    if df.empty:
        raise HTTPException(status_code=400, detail="Uploaded file has no rows.")

    columns = infer_columns(df)
    dataset_name = name or (file.filename or "uploaded_dataset").rsplit(".", 1)[0]

    urn = register_dataset_with_schema(
        platform=platform,
        name=dataset_name,
        columns=columns,
        description=description or f"Uploaded from {file.filename}",
        owner_urn=owner_urn,
    )

    column_names = [c["path"] for c in columns]
    store.create_table(urn, column_names)
    row_count = store.insert_rows(urn, df.to_dict(orient="records"))

    return UploadOut(urn=urn, platform=platform, name=dataset_name, row_count=row_count, columns=column_names)


@router.get("/{urn:path}/rows")
def get_rows(urn: str, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)) -> list[dict]:
    """Sample rows from an uploaded dataset's local store, for the UI to
    show and let a user pick one to edit."""
    try:
        return store.get_rows(urn, limit=limit, offset=offset)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No uploaded data for {urn} (was it uploaded via POST /sources/upload?)")


@router.post("/{urn:path}/rows/{row_id}/edit-and-check", response_model=EditAndCheckOut)
def edit_and_check_row(urn: str, row_id: int, body: EditCellIn) -> EditAndCheckOut:
    """The editable-injection mechanism: sets one field on one row to
    whatever value the user typed in the UI (not a hardcoded constant),
    then evaluates every rule attached to this asset against the edited
    row and self-reports each result to DataHub -- the next
    GET /pipeline/overview or /assets call will reflect it, the same way
    it reflects any other real assertion result."""
    try:
        row = store.set_cell(urn, row_id, body.column, body.value)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No row {row_id} for {urn}.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    checks = check_runner.run_checks_for_row(urn, row)
    return EditAndCheckOut(row=row, checks=[CheckResultOut(**c) for c in checks])
