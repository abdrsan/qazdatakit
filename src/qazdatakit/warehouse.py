"""Opt-in local archive of unfiltered SDK selections. No pickle or remote SQL."""

import json
import math
import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, get_args

import pandas as pd

from .catalog import DataError

DIGEST_FORMAT = 2
ValueChange = Literal["filled", "cleared", "revised", "unchanged", "unclassified"]
VALUE_CHANGES = get_args(ValueChange)


def _stable(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        k: v
        for k, v in meta.items()
        if k
        not in ("requests", "retrieved_at", "live_check", "checked", "quality_flags")
    }


def _digest_v1(meta: dict[str, Any], encoded: list[str]) -> str:
    """Legacy digest: records and stable metadata only. Column types are NOT covered."""
    return sha256(
        json.dumps([_stable(meta), encoded], sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def _digest(meta: dict[str, Any], encoded: list[str], types: dict[str, str]) -> str:
    """Format v2: records, stable metadata and the column type map under one sum."""
    return sha256(
        json.dumps(
            {
                "format": DIGEST_FORMAT,
                "metadata": _stable(meta),
                "types": types,
                "records": encoded,
            },
            sort_keys=True,
            allow_nan=False,
        ).encode()
    ).hexdigest()


class _IncompatibleTypes(DataError):
    """A legacy type map cannot safely reconstruct the recorded scalars."""


def _restore_legacy(
    records: list[dict[str, Any]], types: dict[str, str]
) -> pd.DataFrame:
    # A legacy checksum does not cover dtype names. Only try scalar types
    # used for JSON observations, never arbitrary pandas extension names.
    scalar = r"object|str|string|bool|boolean|(?:u?int|U?Int)(?:8|16|32|64)|float16|[fF]loat(?:32|64)"
    if not types or not all(re.fullmatch(scalar, dtype) for dtype in types.values()):
        raise _IncompatibleTypes("Unsupported legacy archive type")
    if not records or any(
        not isinstance(row, dict) or row.keys() != types.keys() for row in records
    ):
        raise _IncompatibleTypes(
            "Legacy archive type map does not match record columns"
        )
    try:
        frame = pd.DataFrame(records, dtype=object).astype(types)
        restored = frame.astype(object).where(frame.notna(), None).to_dict("records")
        # Python equality alone treats True, 1 and 1.0 as interchangeable.
        if json.dumps(restored, allow_nan=False, sort_keys=True) != json.dumps(
            records, allow_nan=False, sort_keys=True
        ):
            raise _IncompatibleTypes(
                "Legacy archive type conversion changed observations"
            )
    except (ValueError, TypeError, OverflowError) as exc:
        raise _IncompatibleTypes("Invalid legacy archive type conversion") from exc
    return frame


def _version(version: int) -> None:
    if type(version) is not int or not 1 <= version < 2**63:
        raise ValueError("Expected a positive SQLite version number")


class Warehouse:
    def __init__(self, path: Path):
        self.path = path.resolve()

    def _reader(self) -> sqlite3.Connection:
        if not self.path.is_file():
            raise ValueError("Local archive does not exist")
        return sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)

    def initialize(self) -> None:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS refresh_state(
              dataset TEXT PRIMARY KEY, version INTEGER, checked TEXT NOT NULL,
              fetched TEXT, failure TEXT, validators TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS versions(
              version INTEGER PRIMARY KEY, dataset TEXT NOT NULL,
              digest TEXT NOT NULL, retrieved TEXT NOT NULL, checked TEXT NOT NULL,
              metadata TEXT NOT NULL, types TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS series_versions ON versions(dataset,version);
            CREATE TABLE IF NOT EXISTS observations(
              version INTEGER, position INTEGER, period TEXT NOT NULL, area TEXT,
              value NUMERIC, record TEXT NOT NULL, PRIMARY KEY(version,position));
            """)

    def history(self, key: str) -> list[dict[str, Any]]:
        with closing(self._reader()) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    "SELECT version,digest,retrieved,checked FROM versions WHERE dataset=? ORDER BY version DESC",
                    (key,),
                )
            ]

    def state(self, key: str) -> dict[str, Any]:
        with closing(self._reader()) as db:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='refresh_state'"
            ).fetchone():
                return {}
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM refresh_state WHERE dataset=?", (key,)
            ).fetchone()
            if not row:
                return {}
            state = dict(row)
            state["validators"] = json.loads(state["validators"])
            return state

    @staticmethod
    def _record(
        db: sqlite3.Connection,
        key: str,
        version: int | None,
        checked: str,
        fetched: str | None,
        failure: str | None,
        validators: dict[str, Any],
    ) -> None:
        db.execute(
            """INSERT INTO refresh_state VALUES(?,?,?,?,?,?)
        ON CONFLICT(dataset) DO UPDATE SET version=excluded.version, checked=excluded.checked,
        fetched=excluded.fetched, failure=excluded.failure, validators=excluded.validators
        WHERE excluded.checked>=refresh_state.checked""",
            (key, version, checked, fetched, failure, json.dumps(validators)),
        )

    def record_check(
        self,
        key: str,
        version: int | None,
        checked: str,
        fetched: str | None,
        failure: str | None,
        validators: dict[str, Any],
    ) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT max(version) FROM versions WHERE dataset=?", (key,)
            ).fetchone()[0]
            if current != version:
                raise DataError("Archive changed during refresh")
            if not failure and version is not None:
                db.execute(
                    "UPDATE versions SET checked=max(checked,?) WHERE version=?",
                    (checked, version),
                )
            self._record(db, key, version, checked, fetched, failure, validators)

    def save(
        self,
        frame: pd.DataFrame,
        *,
        validators: dict[str, Any] | None = None,
        expected_version: int | None | Literal["unchecked"] = "unchecked",
    ) -> int:
        meta = {str(k): v for k, v in frame.attrs.items()}
        meta.pop("quality_flags", None)
        key = meta["id"]
        received = meta["retrieved_at"]
        records = frame.astype(object).where(frame.notna(), None).to_dict("records")
        encoded = [json.dumps(r, allow_nan=False, ensure_ascii=False) for r in records]
        types = {str(k): v for k, v in frame.dtypes.astype(str).items()}
        digest = _digest(meta, encoded, types)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            last = db.execute(
                "SELECT version,digest,checked FROM versions WHERE dataset=? ORDER BY version DESC LIMIT 1",
                (key,),
            ).fetchone()
            # Compare inside BEGIN IMMEDIATE, including first writes to an empty series.
            if expected_version != "unchecked" and expected_version != (
                last[0] if last else None
            ):
                raise DataError("Archive changed during refresh")
            if last and last[1] == digest:
                db.execute(
                    "UPDATE versions SET checked=max(checked,?) WHERE version=?",
                    (received, last[0]),
                )
                if validators is not None:
                    self._record(db, key, last[0], received, received, None, validators)
                return int(last[0])
            if last and received < last[2]:
                raise ValueError("Older retrieval cannot replace newer local data")
            cur = db.execute(
                "INSERT INTO versions(dataset,digest,retrieved,checked,metadata,types) VALUES(?,?,?,?,?,?)",
                (
                    key,
                    digest,
                    received,
                    received,
                    json.dumps(meta),
                    json.dumps(types, sort_keys=True),
                ),
            )
            version = cur.lastrowid
            assert version is not None
            db.executemany(
                "INSERT INTO observations VALUES(?,?,?,?,?,?)",
                (
                    (
                        version,
                        i,
                        r["date"],
                        r.get("region", r.get("currency")),
                        r["value"],
                        encoded[i],
                    )
                    for i, r in enumerate(records)
                ),
            )
            if validators is not None:
                self._record(db, key, version, received, received, None, validators)
            return version

    def _load(
        self, key: str, version: int | None
    ) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, str]]:
        with closing(self._reader()) as db:
            db.execute("BEGIN")
            return self._load_from(db, key, version)

    def _load_from(
        self, db: sqlite3.Connection, key: str, version: int | None
    ) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, str]]:
        if version is not None:
            _version(version)
        row = db.execute(
            "SELECT version,metadata,types,digest FROM versions WHERE dataset=? AND (? IS NULL OR version=?) ORDER BY version DESC LIMIT 1",
            (key, version, version),
        ).fetchone()
        if not row:
            raise ValueError("No matching local version")
        encoded = [
            r[0]
            for r in db.execute(
                "SELECT record FROM observations WHERE version=? ORDER BY position",
                (row[0],),
            )
        ]
        meta = json.loads(row[1])
        types = json.loads(row[2])
        if (
            not isinstance(meta, dict)
            or not isinstance(types, dict)
            or not all(isinstance(value, str) for value in types.values())
        ):
            raise DataError("Invalid archive metadata")
        if meta.get("id") != key:
            raise DataError("Local archive content does not match its saved digest")
        if _digest(meta, encoded, types) == row[3]:
            meta.update(
                mode="warehouse",
                version=row[0],
                digest=row[3],
                digest_format=DIGEST_FORMAT,
            )
            if meta.get("digest_migrated_from") == "v1":
                # The original v1 digest never covered the type map, so a
                # migrated row cannot claim the same trust as a row that was
                # digested under v2 at capture time.
                meta.update(
                    digest_format="v2-migrated",
                    integrity="Migrated from legacy digest v1 after re-verification. The original digest did not cover column types; re-fetch from the publisher for full verification.",
                )
        elif _digest_v1(meta, encoded) == row[3]:
            # Pre-v2 row: content and metadata verified, but the type map was never
            # covered by the saved digest. Surface the weaker guarantee explicitly.
            meta.update(
                mode="warehouse",
                version=row[0],
                digest=row[3],
                digest_format="v1-legacy",
                integrity="Content and metadata verified under legacy digest format v1. Column types were not covered; run `qazdata upgrade` after reviewing the source.",
            )
        else:
            raise DataError("Local archive content does not match its saved digest")
        return meta, [json.loads(r) for r in encoded], types

    def verify(self, key: str | None = None) -> dict[str, Any]:
        """Check digests and legacy type compatibility in one read-only snapshot."""
        counts = {"v2": 0, "v1-legacy": 0, "v2-migrated": 0, "rejected": 0}
        versions = []
        with closing(self._reader()) as db:
            db.execute("BEGIN")
            rows = db.execute(
                "SELECT dataset,version FROM versions"
                + (" WHERE dataset=?" if key is not None else "")
                + " ORDER BY dataset,version",
                () if key is None else (key,),
            )
            for dataset, version in rows:
                item = {"dataset": dataset, "version": version}
                try:
                    meta, records, types = self._load_from(db, dataset, version)
                    status = (
                        "v2"
                        if meta["digest_format"] == DIGEST_FORMAT
                        else meta["digest_format"]
                    )
                    if status != "v2":
                        _restore_legacy(records, types)
                    elif not all(isinstance(record, dict) for record in records):
                        status = "rejected"
                except _IncompatibleTypes:
                    status = "rejected"
                    item["reason"] = "incompatible_types"
                except (
                    DataError,
                    TypeError,
                    ValueError,
                    OverflowError,
                    RecursionError,
                ):
                    status = "rejected"
                counts[status] += 1
                versions.append({**item, "status": status})
        if not versions:
            raise ValueError("No matching local versions")
        return {"checked": len(versions), "counts": counts, "versions": versions}

    def upgrade(self, key: str | None = None) -> dict[str, int]:
        """Re-digest legacy rows under format v2 after v1 verification.

        A row is upgraded only when its stored digest still matches the v1
        formula over the stored metadata and records. Rows that match v2 are
        left untouched; rows matching neither are reported as rejected and
        must be re-fetched from the publisher, not trusted.
        """
        summary = {"verified_v1": 0, "upgraded": 0, "already_v2": 0, "rejected": 0}
        if not self.path.is_file():
            raise ValueError("Local archive does not exist")
        with (
            closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)) as db,
            db,
        ):
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT version,dataset,metadata,types,digest FROM versions"
                + (" WHERE dataset=?" if key is not None else ""),
                (() if key is None else (key,)),
            ).fetchall()
            for version, dataset, meta_json, types_json, digest in rows:
                try:
                    meta = json.loads(meta_json)
                    types = json.loads(types_json)
                    if (
                        not isinstance(meta, dict)
                        or meta.get("id") != dataset
                        or not isinstance(types, dict)
                        or not all(isinstance(v, str) for v in types.values())
                    ):
                        raise ValueError("Invalid archive metadata")
                    json.dumps([meta, types], allow_nan=False)
                except (TypeError, ValueError):
                    summary["rejected"] += 1
                    continue
                encoded = [
                    r[0]
                    for r in db.execute(
                        "SELECT record FROM observations WHERE version=? ORDER BY position",
                        (version,),
                    )
                ]
                current = _digest(meta, encoded, types) == digest
                if not current and _digest_v1(meta, encoded) != digest:
                    summary["rejected"] += 1
                    continue
                if not current or meta.get("digest_migrated_from") == "v1":
                    try:
                        _restore_legacy([json.loads(row) for row in encoded], types)
                    except (_IncompatibleTypes, TypeError, ValueError, RecursionError):
                        summary["rejected"] += 1
                        continue
                if current:
                    summary["already_v2"] += 1
                else:
                    summary["verified_v1"] += 1
                    meta["digest_migrated_from"] = "v1"
                    db.execute(
                        "UPDATE versions SET digest=?, metadata=? WHERE version=?",
                        (_digest(meta, encoded, types), json.dumps(meta), version),
                    )
                    summary["upgraded"] += 1
        return summary

    def read(self, key: str, version: int | None) -> pd.DataFrame:
        meta, records, types = self._load(key, version)
        if meta["digest_format"] == DIGEST_FORMAT:
            frame = pd.DataFrame(records, dtype=object).astype(types)
        else:
            frame = _restore_legacy(records, types)
        frame.attrs.update(meta)
        return frame

    def revisions(
        self,
        key: str,
        before: int,
        after: int,
        limit: int,
        offset: int,
        *,
        value_change: ValueChange | None = None,
    ) -> dict[str, Any]:
        """Compare exact archived rows without assuming historical geographic equivalence."""
        _version(before)
        _version(after)
        if before >= after or not 1 <= limit <= 500 or offset < 0:
            raise ValueError(
                "Expected increasing versions, limit 1..500 and offset >= 0"
            )
        old_meta, old, _ = self._load(key, before)
        new_meta, new, _ = self._load(key, after)
        x, y = _stable(old_meta), _stable(new_meta)
        evidence = (
            "version",
            "digest",
            "source",
            "indicator",
            "unit",
            "source_updated",
            "retrieved_at",
            "url",
        )
        return {
            "id": key,
            "before": before,
            "after": after,
            "captures": {
                side: {field: meta[field] for field in evidence}
                for side, meta in (("before", old_meta), ("after", new_meta))
            },
            **compare_records(
                old,
                new,
                dimension="currency" if key == "exchange_rates" else "region",
                limit=limit,
                offset=offset,
                value_change=value_change,
            ),
            "metadata_changed": sorted(_changed_fields(x, y) - {"version", "digest"}),
        }


def _changed_fields(a: dict[str, Any], b: dict[str, Any]) -> set[str]:
    """Include type and raw representation changes, even when numeric values compare equal."""
    return (a.keys() ^ b.keys()) | {
        key
        for key in a.keys() & b.keys()
        if json.dumps(a[key], sort_keys=True) != json.dumps(b[key], sort_keys=True)
    }


def _value_change(a: dict[str, Any], b: dict[str, Any]) -> ValueChange:
    """Describe normalized values only for a key present in both captures."""
    for row in (a, b):
        if "value" not in row:
            return "unclassified"
        value = row["value"]
        if (
            value is not None
            and type(value) is not int
            and not (type(value) is float and math.isfinite(value))
        ):
            return "unclassified"
    if a["value"] == b["value"]:
        return "unchanged"
    if a["value"] is None:
        return "filled"
    if b["value"] is None:
        return "cleared"
    return "revised"


def compare_records(
    old: list[dict[str, Any]],
    new: list[dict[str, Any]],
    *,
    dimension: str,
    limit: int,
    offset: int,
    overlap_only: bool = False,
    value_change: ValueChange | None = None,
) -> dict[str, Any]:
    """Compare stored fields exactly. Partial pages can only establish changes on shared keys."""

    def index(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
        by_key = {(row["date"], row[dimension]): row for row in rows}
        if len(by_key) != len(rows):
            raise DataError("Ambiguous archive observation keys")
        return by_key

    if value_change is not None and value_change not in VALUE_CHANGES:
        raise ValueError(f"Expected value_change in {VALUE_CHANGES}")
    value_counts = dict.fromkeys(VALUE_CHANGES, 0)
    left, right = index(old), index(new)
    counts = {"added": 0, "removed": 0, "changed": 0}
    changes = []
    total = 0
    keys = left.keys() & right.keys() if overlap_only else left.keys() | right.keys()
    for period, area in sorted(keys):
        a, b = left.get((period, area)), right.get((period, area))
        fields = _changed_fields(a, b) if a is not None and b is not None else set()
        if not fields and a is not None and b is not None:
            continue
        kind = "added" if a is None else "removed" if b is None else "changed"
        transition = _value_change(a, b) if a is not None and b is not None else None
        if value_change is not None and transition != value_change:
            continue
        if transition is not None:
            value_counts[transition] += 1
        counts[kind] += 1
        if offset <= total < offset + limit:
            changes.append(
                {
                    "date": period,
                    dimension: area,
                    "change": kind,
                    "value_change": transition,
                    "changed_fields": sorted(fields),
                    "before": a,
                    "after": b,
                }
            )
        total += 1
    return {
        "counts": counts,
        "value_change_counts": value_counts,
        "total": total,
        "offset": offset,
        "rows": changes,
        "shared_keys": len(left.keys() & right.keys()),
        "overlap_only": overlap_only,
    }
