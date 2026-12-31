"""BNS tables 5676 and 6584. Keep the publisher's dimensions separate."""

import re
from datetime import date
from io import BytesIO
from typing import Any
from zipfile import ZipFile

from defusedxml import ElementTree
from openpyxl import load_workbook

from ..catalog import DataError, Dataset
from ..geography import current_kato
from ..normalization import number, region
from ..transport import Transport
from .public import Rows, population_value


def check_workbook(payload: BytesIO) -> None:
    """Check package and worksheet identity before a name-based lookup."""
    with ZipFile(payload) as archive:
        entries = archive.infolist()
        if len(entries) > 300 or sum(i.file_size for i in entries) > 32_000_000:
            raise DataError("Workbook exceeds size limits")
        if len(set(archive.namelist())) != len(entries):
            raise DataError("Duplicate workbook member")
        root = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        sheets = root.findall("{*}sheets/{*}sheet")
        titles = [sheet.attrib["name"].strip().casefold() for sheet in sheets]
        ids = [sheet.attrib["sheetId"] for sheet in sheets]
        if (
            not all(titles)
            or not titles
            or len(set(titles)) != len(sheets)
            or len(set(ids)) != len(ids)
        ):
            raise DataError("Missing or duplicate worksheet identity")


def _revision(meta: Any, dataset: str) -> str | None:
    row = 17 if dataset == "salary" else 16
    if str(meta[f"A{row}"].value).strip().rstrip(":") != "Дата последней актуализации":
        return None
    stamp = meta[f"B{row}"].value
    if not isinstance(stamp, date):
        raise DataError("Invalid BNS revision date")
    return stamp.isoformat()[:10]


def workbook(net: Transport, d: Dataset, area: str) -> tuple[Rows, str | None]:
    payload = BytesIO(net.read(d.url))
    try:
        check_workbook(payload)
        book = load_workbook(payload, read_only=True, data_only=True, keep_links=False)
        try:
            meta = book["Метаданные"]
            revision = _revision(meta, d.id)
            expected = (
                ("Теңге", "Среднемесячная номинальная заработная плата по регионам")
                if d.id == "salary"
                else ("Человек", "Численность населения на начало периода")
            )
            if (
                str(meta["B2"].value) != d.indicator
                or (meta["B4"].value, meta["B3"].value) != expected
            ):
                raise DataError("BNS workbook indicator, definition or unit changed")
            if d.id == "salary":
                return salaries(
                    list(
                        book["квартал"].iter_rows(
                            max_row=45, max_col=256, values_only=True
                        )
                    ),
                    area,
                ), revision
            titles = [s for s in book.sheetnames if re.fullmatch(r"2009-20[0-9]{2}", s)]
            if len(titles) != 1:
                raise DataError(
                    "Expected one BNS population worksheet beginning in 2009"
                )
            return population(
                list(
                    book[titles[0]].iter_rows(max_row=28, max_col=60, values_only=True)
                ),
                area,
                titles[0],
            ), revision
        finally:
            book.close()
    except DataError:
        raise
    except Exception as exc:
        # ZIP, XML and Excel parsers expose different exceptions for damaged workbooks.
        raise DataError(f"BNS workbook contract failed ({type(exc).__name__})") from exc


def salary_area(label: str) -> str | None:
    if label.startswith("город "):
        return region(label.removeprefix("город "))
    return region(label) or region(label + " область") or region("область " + label)


def salaries(table: list[tuple[Any, ...]], area: str) -> Rows:
    matches = [r for r in table[5:] if r[0] and salary_area(str(r[0]).strip()) == area]
    if len(matches) != 1:
        raise DataError("Expected one salary row for selected region")
    row = matches[0]
    year = None
    rows: Rows = []
    for col, (header, period) in enumerate(zip(table[2], table[3], strict=True)):
        if header is not None:
            if not isinstance(header, int) or not 2010 <= header <= 2100:
                raise DataError("Invalid salary year")
            year = header
        if period != "за год":
            continue
        if year != 2010 + len(rows):
            raise DataError("Missing or duplicate salary year")
        raw = row[col]
        marker = {
            None: "blank",
            "-": "absent",
            "х": "confidential",
            "...": "missing",
        }.get(raw)
        amount = None if marker else number(raw)
        rows.append(
            {
                "date": str(year),
                "region": area,
                "value": None if amount is None else float(amount),
                "raw_value": raw,
                "raw_date": f"{year} {period}",
                "raw_region": row[0],
                "observation_status": marker or "reported",
            }
        )
    if len(rows) < 16:
        raise DataError("Incomplete annual salary history")
    return rows


def population(table: list[tuple[Any, ...]], area: str, title: str) -> Rows:
    if (
        table[4][0] != "Код КАТО"
        or table[5][1] != "Все население"
        or str(table[6][1]).strip() != "Республика Казахстан"
    ):
        raise DataError("BNS population totals layout changed")
    code = current_kato(area)
    candidates = [r for r in table[7:27] if code and str(r[0]) == code]
    if area == "Kazakhstan":
        candidates = [table[6]]
    if len(candidates) != 1:
        raise DataError("No unique region in reclassified BNS totals")
    row = candidates[0]
    if salary_area(str(row[1]).strip()) != area:
        raise DataError("BNS KATO and region label disagree")
    rows: Rows = []
    for index, year in enumerate(range(2009, int(title[-4:]) + 1), start=2):
        label = table[4][index]
        if str(label).rstrip("*") != str(year):
            raise DataError("Population year header changed")
        raw = row[index]
        rows.append(
            {
                "date": str(year),
                "region": area,
                "value": population_value(raw),
                "raw_value": raw,
                "raw_date": str(label),
                "raw_region": row[1],
                "kato": code or "national",
            }
        )
    if not rows:
        raise DataError("Missing population years")
    return rows
