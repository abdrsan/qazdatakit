import json
from collections.abc import Mapping
from contextlib import ExitStack
from hashlib import sha256
from io import BytesIO
from itertools import chain
from pathlib import Path
from typing import Any

import pandas as pd

from .catalog import CATALOG, DataError
from .quality import apply_flags, apply_panel_flags, refresh_flags
from .validation import validate


def _csv_digest(data: bytes, dataset: str) -> str:
    return sha256(dataset.encode() + b"\0" + data).hexdigest()


def _panel_scope(meta: Mapping[Any, Any]) -> str:
    series = meta.get("series")
    if (
        not isinstance(series, dict)
        or not series
        or any(not isinstance(key, str) or key not in CATALOG for key in series)
    ):
        raise ValueError("Invalid CSV panel metadata")
    return json.dumps(
        ["panel", sorted(series), meta.get("frequency"), meta.get("geography")]
    )


def read_csv_export(path: str, *, require_metadata: bool = False) -> pd.DataFrame:
    data = Path(path).read_bytes()
    sidecar = Path(str(path) + ".meta.json")
    meta = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    if not isinstance(meta, dict):
        raise DataError("Invalid CSV metadata")
    key = meta.get("id")
    if require_metadata and key is None and "series" not in meta:
        raise DataError(
            "Dataset or panel metadata required. Keep the matching .meta.json "
            "beside the CSV or re-export the selection."
        )
    # Keep labels and codes intact even in columns containing blank cells.
    # Only FX quotes are guaranteed to be text rather than raw numeric observations.
    dtypes = {"date": "string", "kato_current": "string"}
    if key == "exchange_rates":
        dtypes["raw_value"] = "string"
    frame = pd.read_csv(BytesIO(data), dtype=dtypes)
    if key is None and "series" in meta:
        scope = _panel_scope(meta)
        if meta.get("columns") != list(frame) or meta.get("csv_digest") != _csv_digest(
            data, scope
        ):
            raise ValueError("CSV panel metadata mismatch. Re-export the panel.")
        # Rebuild rules from the catalog instead of trusting saved units or flags.
        frame.attrs.update(
            series={name: CATALOG[name].model_dump() for name in meta["series"]},
            frequency=meta.get("frequency"),
            geography=meta.get("geography"),
        )
        return apply_panel_flags(frame, "warn")
    if key is None and "csv_digest" not in meta:
        return frame
    if (
        not isinstance(key, str)
        or key not in CATALOG
        or meta.get("columns") != list(frame)
        or meta.get("csv_digest") != _csv_digest(data, key)
    ):
        raise ValueError(
            "CSV metadata mismatch or legacy export. Re-export with matching metadata."
        )
    frame.attrs.update(
        CATALOG[key].model_dump(),
        columns=list(frame),
        historical_selection=meta.get("historical_selection") is True,
    )
    return apply_flags(frame, "warn")


def result(df: pd.DataFrame, limit: int = 200, offset: int = 0) -> dict[str, Any]:
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError("Expected limit 1..500 and offset >= 0")
    report = result_summary(df, offset)
    page = df.iloc[offset : offset + limit]
    report["rows"] = json.loads(page.to_json(orient="records", double_precision=15))
    return report


def result_summary(df: pd.DataFrame, offset: int = 0) -> dict[str, Any]:
    """Describe the full selection without serializing a page of observations."""
    df = refresh_flags(df)
    return {
        "metadata": dict(df.attrs),
        "quality": validate(df).model_dump(),
        "period": [str(df.date.min()), str(df.date.max())] if len(df) else [],
        "offset": offset,
        "total": len(df),
    }


def _safe_csv(df: pd.DataFrame) -> pd.DataFrame:
    """Prefix spreadsheet-formula-leading text so exports open as values."""

    def literal(value: Any) -> Any:
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    out = df.copy()
    for i, dtype in enumerate(df.dtypes):
        if not pd.api.types.is_numeric_dtype(dtype):
            out.isetitem(i, df.iloc[:, i].map(literal).array)
    return out.rename(columns=literal)


def export(df: pd.DataFrame, path: str | Path) -> None:
    """Serialize before exclusive creation, so a failed conversion leaves no empty file."""
    df = refresh_flags(df)
    p = Path(path)
    buffer = BytesIO()
    if p.suffix == ".csv":
        _safe_csv(df).to_csv(buffer, index=False)
    elif p.suffix == ".json":
        buffer.write(
            df.to_json(
                orient="records", force_ascii=False, double_precision=15
            ).encode()
        )
    elif p.suffix == ".xlsx":
        # Both pandas and openpyxl can truncate text before we inspect the workbook.
        values = chain.from_iterable(df.itertuples(index=False, name=None))
        if any(
            isinstance(value, str) and len(value) > 32767
            for value in chain(df.columns, values)
        ):
            raise ValueError("XLSX text exceeds 32767 characters. Use CSV or JSON.")
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            if df.attrs.get("report") == "economy":
                from .report import write_economy

                write_economy(df, writer)
            else:
                df.to_excel(writer, index=False)
                for row in writer.sheets["Sheet1"].iter_rows():
                    for cell in row:
                        if cell.data_type in {"f", "e"}:
                            cell.data_type = "s"
    elif p.suffix == ".parquet":
        mixed = [
            name
            for name in df
            if isinstance(name, str)
            and name.startswith("raw_")
            and df[name].dropna().map(type).nunique() > 1
        ]
        if mixed:
            df = df.copy()
            for name in mixed:
                df[name] = df[name].map(
                    lambda x: json.dumps(x, ensure_ascii=False, allow_nan=False),
                    na_action="ignore",
                )
            df.attrs["raw_encodings"] = dict.fromkeys(mixed, "JSON scalar")
            if "raw_value" in mixed:
                df.attrs["raw_encoding"] = "JSON scalar"
        df.to_parquet(buffer, index=False, engine="pyarrow")
    else:
        raise ValueError("Use .csv, .json, .xlsx or .parquet")
    if p.suffix == ".csv" and "series" in df.attrs and df.attrs.get("id") is None:
        df = df.copy(deep=False)
        df.attrs.update(
            columns=list(df),
            csv_digest=_csv_digest(buffer.getvalue(), _panel_scope(df.attrs)),
        )
    elif p.suffix == ".csv" and df.attrs.get("id") in CATALOG:
        df = df.copy(deep=False)
        df.attrs["csv_digest"] = _csv_digest(buffer.getvalue(), df.attrs["id"])
    metadata = (
        json.dumps(df.attrs, ensure_ascii=False, indent=1, default=str).encode()
        if df.attrs
        else None
    )
    sidecar = Path(str(p) + ".meta.json")
    # Roll back only files exclusively created by this call.
    with ExitStack() as rollback:
        with p.open("xb") as stream:
            rollback.callback(p.unlink, missing_ok=True)
            if metadata is not None:
                with sidecar.open("xb") as meta:
                    rollback.callback(sidecar.unlink, missing_ok=True)
                    meta.write(metadata)
            elif sidecar.exists() or sidecar.is_symlink():
                raise FileExistsError(f"Existing export metadata: {sidecar}")
            stream.write(buffer.getbuffer())
        rollback.pop_all()
