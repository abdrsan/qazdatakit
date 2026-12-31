"""National annual series with source-specific schema and unit checks."""

import csv
import json
import math
import re
from datetime import datetime
from io import BytesIO, StringIO, TextIOWrapper
from typing import Any
from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree

from ..catalog import ENERGY_BOOK, DataError, Dataset
from ..transport import Transport
from .public import Rows


def energy_metadata(data: bytes) -> str:
    """Read only the small inline metadata sheet, never inflate the data sheet."""
    if not data.startswith(b"PK"):
        return data.decode("utf-8-sig")
    try:
        with ZipFile(BytesIO(data)) as archive:
            name = "xl/worksheets/sheet2.xml"
            if (
                len(archive.infolist()) > 300
                or archive.namelist().count(name) != 1
                or archive.getinfo(name).file_size > 1_000_000
            ):
                raise DataError("Invalid OWID metadata member")
            root = ElementTree.fromstring(archive.read(name))
    except (BadZipFile, KeyError, ValueError, ElementTree.ParseError) as exc:
        raise DataError("Invalid OWID workbook") from exc
    output = StringIO()
    writer = csv.writer(output)
    for index, row in enumerate(root.findall("{*}sheetData/{*}row"), 1):
        cells = row.findall("{*}c")
        if [c.get("r") for c in cells] != [f"{col}{index}" for col in "ABCDE"] or any(
            c.get("t") != "inlineStr" for c in cells
        ):
            raise DataError("OWID metadata layout changed")
        writer.writerow([c.findtext("{*}is/{*}t", "") for c in cells])
    return output.getvalue()


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise DataError("Duplicate IMF key")
    return obj


def _energy(data: bytes) -> list[dict[str, str]]:
    reader = csv.DictReader(
        TextIOWrapper(BytesIO(data), encoding="utf-8-sig", newline="")
    )
    header = reader.fieldnames
    if (
        not header
        or len(header) != len(set(header))
        or not {"iso_code", "year", "country"} <= set(header)
    ):
        raise DataError("Invalid energy CSV header")
    rows = []
    for row in reader:
        if row["iso_code"] == "KAZ" or row["country"] == "Kazakhstan":
            if (
                row["iso_code"] != "KAZ"
                or row["country"] != "Kazakhstan"
                or None in row
                or None in row.values()
            ):
                raise DataError("Invalid Kazakhstan CSV row")
            rows.append(row)
    return rows


def annual(net: Transport, d: Dataset) -> tuple[Rows, str | None, dict[str, Any]]:
    code = d.indicator
    updated = None
    cutoff = None
    extra: dict[str, Any] = {}
    if d.source == "IMF WEO":
        doc = json.loads(net.read(d.url), object_pairs_hook=_unique)
        meta = doc["indicators"][code]
        cutoff = meta["projection-year"]
        if (
            meta["dataset"] != "WEO"
            or meta["unit"] != d.unit
            or type(cutoff) != int
            or not 1900 < cutoff < 2200
            or meta["label"].strip().replace("\n", " ") != d.names["en"]
        ):
            raise DataError("IMF definition or projection cutoff changed")
        updated = datetime.fromisoformat(meta["last-modified"]).date().isoformat()
        extra.update(
            projection_year=cutoff,
            release=meta["source"],
            methodology=meta["description"],
        )
        values = list(doc["values"][code]["KAZ"].items())
        country = "KAZ"
    else:
        book = csv.DictReader(StringIO(net.read_parsed(ENERGY_BOOK, energy_metadata)))
        fields = book.fieldnames
        if (
            not fields
            or len(fields) != len(set(fields))
            or not {"column", "title", "description", "unit", "source"} <= set(fields)
        ):
            raise DataError("Invalid OWID codebook header")
        matches = [r for r in book if r["column"] == code]
        if (
            len(matches) != 1
            or None in matches[0]
            or None in matches[0].values()
            or matches[0]["unit"] != d.unit
            or matches[0]["title"] != d.names["en"]
        ):
            raise DataError("OWID variable or unit changed")
        extra.update(
            credits=matches[0]["source"], methodology=matches[0]["description"]
        )
        values = [(r["year"], r[code]) for r in net.read_parsed(d.url, _energy)]
        country = "Kazakhstan"
    rows: Rows = []
    seen = set()
    for year, raw in values:
        if not re.fullmatch("[0-9]{4}", year) or year in seen:
            raise DataError("Invalid or duplicate annual observation")
        seen.add(year)
        if cutoff is not None:
            if int(year) >= cutoff:
                continue
            if raw is not None and type(raw) not in (float, int):
                raise DataError("Invalid IMF observation")
        value = None if raw is None or raw == "" else float(raw)
        if value is not None and not math.isfinite(value):
            raise DataError("Non-finite observation")
        rows.append(
            {
                "date": year,
                "region": "Kazakhstan",
                "value": value,
                "raw_value": raw,
                "raw_region": country,
                "raw_date": year,
            }
        )
    if not any(r["value"] is not None for r in rows):
        raise DataError("No numeric Kazakhstan history")
    return rows, updated, extra
