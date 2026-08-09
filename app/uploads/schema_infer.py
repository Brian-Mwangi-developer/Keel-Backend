"""
Reads an uploaded CSV/Parquet FILE and infers a schema Keel can register in
DataHub plus a local row store can hold. Pure file parsing -- no connection
to any warehouse (see requirements.txt's note on why pandas/pyarrow are the
one exception to "Keel reads through DataHub only").
"""
import io
import re

import pandas as pd


def sanitize_column(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", str(name).strip())
    return clean or "column"


def read_table(file_bytes: bytes, filename: str) -> pd.DataFrame:
    if filename.lower().endswith(".parquet"):
        df = pd.read_parquet(io.BytesIO(file_bytes))
    else:
        df = pd.read_csv(io.BytesIO(file_bytes))
    df.columns = [sanitize_column(c) for c in df.columns]
    return df


_DTYPE_TO_NATIVE = {
    "int": "int",
    "float": "double",
    "bool": "boolean",
    "datetime": "timestamp",
}


def infer_columns(df: pd.DataFrame) -> list[dict]:
    """Returns [{"path": col, "native_type": <DataHub-recognized type string>}] --
    the shape mutations.register_dataset_with_schema expects."""
    out = []
    for col in df.columns:
        dtype = str(df[col].dtype)
        native = next((v for k, v in _DTYPE_TO_NATIVE.items() if dtype.startswith(k)), "string")
        out.append({"path": col, "native_type": native})
    return out
