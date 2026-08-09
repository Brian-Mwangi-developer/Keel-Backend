"""
Local row-level storage for datasets Keel itself ingested via CSV/Parquet
upload (POST /sources/upload). Scoped ONLY to Keel's own uploaded demo
data, never a general warehouse integration -- see requirements.txt.

Why a local store at all, given the rest of Keel deliberately reads
pipeline state through DataHub only: DataHub holds METADATA (schema,
lineage, ownership, assertion results), not raw row data -- it was never
meant to. The editable-injection demo needs an actual place to view and
edit one row's value before it's checked (see app/uploads/check_runner.py),
and DataHub has nowhere for that. SQLite is the simplest thing that can
hold arbitrary uploaded tabular data locally without adding a warehouse
dependency to the rest of the app.
"""
import json
import sqlite3
import uuid
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "uploads.db"


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS _datasets (urn TEXT PRIMARY KEY, table_name TEXT, columns TEXT)")
    return conn


def _table_name_for(urn: str) -> str:
    # Deterministic, injection-safe -- never built from user input directly.
    return "upload_" + uuid.uuid5(uuid.NAMESPACE_URL, urn).hex[:16]


def _lookup(conn: sqlite3.Connection, urn: str) -> tuple[str, list[str]]:
    row = conn.execute("SELECT table_name, columns FROM _datasets WHERE urn = ?", (urn,)).fetchone()
    if row is None:
        raise KeyError(f"No local upload store for {urn}")
    return row["table_name"], json.loads(row["columns"])


def create_table(urn: str, columns: list[str]) -> str:
    """Registers a new local table for `urn`. All columns stored as TEXT --
    app/uploads/check_runner.py casts as needed based on each rule's own
    operator, same convention used everywhere else in this codebase."""
    conn = _connect()
    table_name = _table_name_for(urn)
    col_defs = ", ".join(f'"{c}" TEXT' for c in columns)  # column names are pre-sanitized by schema_infer.py
    conn.execute(f'CREATE TABLE IF NOT EXISTS "{table_name}" (_row_id INTEGER PRIMARY KEY AUTOINCREMENT, {col_defs})')
    conn.execute(
        "INSERT OR REPLACE INTO _datasets (urn, table_name, columns) VALUES (?, ?, ?)",
        (urn, table_name, json.dumps(columns)),
    )
    conn.commit()
    conn.close()
    return table_name


def insert_rows(urn: str, rows: list[dict]) -> int:
    conn = _connect()
    table_name, columns = _lookup(conn, urn)
    col_list = ", ".join(f'"{c}"' for c in columns)
    placeholders = ", ".join("?" for _ in columns)
    conn.executemany(
        f'INSERT INTO "{table_name}" ({col_list}) VALUES ({placeholders})',
        [tuple("" if r.get(c) is None else str(r.get(c)) for c in columns) for r in rows],
    )
    conn.commit()
    n = conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
    conn.close()
    return n


def get_rows(urn: str, limit: int = 50, offset: int = 0) -> list[dict]:
    conn = _connect()
    table_name, _ = _lookup(conn, urn)
    rows = conn.execute(f'SELECT * FROM "{table_name}" ORDER BY _row_id LIMIT ? OFFSET ?', (limit, offset)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_row(urn: str, row_id: int) -> dict | None:
    conn = _connect()
    table_name, _ = _lookup(conn, urn)
    row = conn.execute(f'SELECT * FROM "{table_name}" WHERE _row_id = ?', (row_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def set_cell(urn: str, row_id: int, column: str, value: str) -> dict:
    """Edits a single field on a single row -- this IS the mechanism behind
    'edit a value in the UI, then trigger a check,' not a hardcoded
    injection. Returns the full updated row."""
    conn = _connect()
    table_name, columns = _lookup(conn, urn)
    if column not in columns:
        conn.close()
        raise ValueError(f"Unknown column '{column}' for {urn}. Known columns: {columns}")
    conn.execute(f'UPDATE "{table_name}" SET "{column}" = ? WHERE _row_id = ?', (value, row_id))
    conn.commit()
    row = conn.execute(f'SELECT * FROM "{table_name}" WHERE _row_id = ?', (row_id,)).fetchone()
    conn.close()
    if row is None:
        raise KeyError(f"No row {row_id} for {urn}")
    return dict(row)


def row_count(urn: str) -> int:
    conn = _connect()
    table_name, _ = _lookup(conn, urn)
    n = conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
    conn.close()
    return n
