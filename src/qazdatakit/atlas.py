"""Local, versioned Kazakhstan regional analytics. No implicit network fallback."""

import json
import os
from functools import cached_property
from hashlib import sha256
from io import BytesIO
from math import prod
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .catalog import CATALOG, DataError
from .connectors.workbooks import check_workbook, salaries
from .geography import EDITION, RECORDS, SOURCE
from .normalization import key, region

Row = dict[str, Any]
FIELDS = (
    "total",
    "male",
    "female",
    "urban",
    "urban_male",
    "urban_female",
    "rural",
    "rural_male",
    "rural_female",
)
HEADERS = (
    "Всего",
    "мужчины",
    "женщины",
    "городское население",
    "мужчины в составе городского населения",
    "женщины в составе городского населения",
    "сельское население",
    "мужчины в составе сельского населения",
    "женщины в составе сельского населения",
)
AREAS = {v[0]: name for name, v in RECORDS.items()}


def change(a: float | None, b: float | None, factor: float = 1) -> float | None:
    return None if not a or b is None else round(100 * (b / a / factor - 1), 2)


class Atlas:
    """Read trusted local publisher copies. Start a new instance to refresh."""

    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or os.environ.get("QAZDATAKIT_ATLAS_ROOT", ".research"))
        self.sources: dict[str, Row] = {}

    def _read(self, name: str, url: str) -> bytes:
        path = self.root / name
        if not path.is_file():
            raise ValueError(
                f"Atlas snapshot {name} is missing under {self.root}. "
                "Place original publisher downloads there or set QAZDATAKIT_ATLAS_ROOT; see SOURCES.md."
            )
        if path.stat().st_size > 24_000_000:
            raise DataError("Snapshot exceeds size limit")
        data = path.read_bytes()
        self.sources[name] = {
            "url": url,
            "sha256": sha256(data).hexdigest(),
            "retrieved_at": None,
        }
        return data

    def _sheet(
        self, name: str, sheet: str, rows: int, cols: int
    ) -> list[tuple[Any, ...]]:
        ds = {"pop.xlsx": "population_recast", "salary.xlsx": "salary"}.get(name)
        stream = BytesIO(self._read(name, CATALOG[ds].url if ds else SOURCE))
        try:
            check_workbook(stream)
            book = load_workbook(
                stream, read_only=True, data_only=True, keep_links=False
            )
            try:
                if ds:
                    meta = book["Метаданные"]
                    expected_name = (
                        "Численность населения на начало периода"
                        if ds == "population_recast"
                        else "Среднемесячная номинальная заработная плата по регионам"
                    )
                    if (
                        meta["B3"].value != expected_name
                        or str(meta["B2"].value) != CATALOG[ds].indicator
                        or meta["B4"].value
                        != ("Человек" if ds == "population_recast" else "Теңге")
                    ):
                        raise DataError("Unexpected BNS indicator or unit")
                table = list(
                    book[sheet].iter_rows(
                        max_row=rows + 1, max_col=cols, values_only=True
                    )
                )
                if len(table) > rows and any(table[-1]):
                    raise DataError("Unexpected additional workbook records")
                return table[:rows]
            finally:
                book.close()
        except Exception as exc:
            raise DataError(f"Invalid {name}: {exc}") from exc

    @cached_property
    def places(self) -> dict[str, Row]:
        table = self._sheet("kato.xlsx", "katonew1", 15576, 9)
        if table[0] != (
            "te",
            "ab",
            "cd",
            "ef",
            "hij",
            "k",
            "kaz_name",
            "rus_name",
            "nn",
        ):
            raise DataError("KATO header changed")
        out = {}
        for row in table[1:]:
            code = str(row[0])
            parent = code[:2] + "0000000"
            if not (
                code.isdecimal()
                and len(code) == 9
                and parent in AREAS
                and code not in out
            ):
                raise DataError("Unexpected KATO code or duplicate")
            out[code] = {
                **dict(zip(table[0], row, strict=True)),
                "code": code,
                "region": AREAS[parent],
            }
        if len(out) != 15575 or any(
            c not in out or out[c]["rus_name"] != RECORDS[a][2]
            for c, a in AREAS.items()
        ):
            raise DataError("Unexpected KATO snapshot")
        return out

    def _report(self, rows: list[Row], *files: str) -> Row:
        return {
            "mode": "snapshot",
            "kato_edition": EDITION,
            "sources": {f: self.sources[f] for f in files},
            "rows": rows,
        }

    @cached_property
    def _names(self) -> list[tuple[Row, str, str]]:
        return [
            (r, key(str(r["kaz_name"])), key(str(r["rus_name"])))
            for r in self.places.values()
        ]

    def search(
        self, query: str = "", area: str | None = None, limit: int = 50, offset: int = 0
    ) -> Row:
        """Literal bilingual name search or KATO prefix. Preserve ambiguous hits."""
        target = region(area) if area else None
        if (area and target not in RECORDS) or not 1 <= limit <= 500 or offset < 0:
            raise ValueError("Check region, limit (1..500) and offset")
        q = key(query)
        if not q:
            candidates = iter(self.places.values())
        elif q.isdigit():
            candidates = (r for code, r in self.places.items() if code.startswith(q))
        else:
            candidates = (r for r, kk, ru in self._names if q in kk or q in ru)
        hits = [r for r in candidates if not target or r["region"] == target]
        return {
            **self._report(
                [r.copy() for r in hits[offset : offset + limit]], "kato.xlsx"
            ),
            "total": len(hits),
            "offset": offset,
        }

    @cached_property
    def population(self) -> dict[str, dict[int, Row]]:
        table = self._sheet("pop.xlsx", "по районам", 255, 165)
        years = list(range(2009, 2027))
        if (
            table[2][0] != "КАТО"
            or [table[2][2], *table[3][20:164:18]] != list(HEADERS)
            or list(table[4][2:164]) != years * 9
            or table[4][164] is not None
        ):
            raise DataError("District dimensions or years changed")
        out: dict[str, dict[int, Row]] = {}
        for row in table[6:]:
            if not any(row):
                continue
            code = str(row[0])
            if code in out or code not in self.places:
                raise DataError("Duplicate or unmatched district code")
            out[code] = {}
            for i, y in enumerate(years, 2):
                raw = dict(zip(FIELDS, row[i:164:18], strict=True))
                if any(
                    v != "-" and (type(v) is not int or v < 0) for v in raw.values()
                ):
                    raise DataError("Unexpected population value")
                values: Row = {k: None if v == "-" else v for k, v in raw.items()}
                checks = []
                for a, b, c in (
                    ("total", "male", "female"),
                    ("total", "urban", "rural"),
                    ("urban", "urban_male", "urban_female"),
                    ("rural", "rural_male", "rural_female"),
                ):
                    if (
                        all(values[k] is not None for k in (a, b, c))
                        and values[a] != values[b] + values[c]
                    ):
                        checks.append(a + " != " + b + " + " + c)
                out[code][y] = {
                    "year": y,
                    "code": code,
                    "raw_name": row[1],
                    **values,
                    "raw": raw,
                    "issues": checks,
                }
        if len(out) != 248 or not AREAS.keys() <= out.keys():
            raise DataError("District coverage changed")
        return out

    def district(self, code: str, start: int = 2009, end: int = 2026) -> Row:
        if (
            type(start) is not int
            or type(end) is not int
            or not 2009 <= start <= end <= 2026
        ):
            raise ValueError("Expected 2009..2026")
        if code not in self.population:
            raise ValueError("No BNS population series for this KATO code")
        series = self.population[code]
        return {
            **self._report(
                [series[y] for y in range(start, end + 1)], "kato.xlsx", "pop.xlsx"
            ),
            "place": self.places[code],
            "unit": "people at January 1",
            "growth_pct": change(series[start]["total"], series[end]["total"]),
            "note": "Publisher history. Current KATO does not establish historical boundaries. Dash retained as null.",
        }

    @cached_property
    def wages(self) -> dict[str, dict[int, Row]]:
        table = self._sheet("salary.xlsx", "квартал", 49, 256)
        return {
            a: {int(r["date"]): r for r in salaries(table, a)}
            for a in [*RECORDS, "Kazakhstan"]
        }

    @cached_property
    def cpi(self) -> dict[int, float]:
        d = CATALOG["inflation"]
        meta, items = json.loads(self._read("cpi", d.url))
        if (
            meta["pages"] != 1
            or meta["total"] != len(items)
            or str(meta["sourceid"]) != "2"
        ):
            raise DataError("Incomplete WDI snapshot")
        self.sources["cpi"]["updated"] = meta["lastupdated"]
        rates = {}
        seen = set()
        for r in items:
            y = int(r["date"])
            if (
                r["indicator"]["id"] != d.indicator
                or r["countryiso3code"] != "KAZ"
                or y in seen
            ):
                raise DataError("Unexpected WDI series")
            seen.add(y)
            if r["value"] is not None:
                if not -100 < r["value"] < float("inf"):
                    raise DataError("Invalid CPI")
                rates[y] = float(r["value"])
        return rates

    def compare(self, start: int, end: int) -> Row:
        """Annual mean nominal salary and Jan 1 population at both endpoints."""
        if (
            type(start) is not int
            or type(end) is not int
            or not 2010 <= start < end <= 2025
        ):
            raise ValueError("Expected 2010 <= start < end <= 2025")
        if any(y not in self.cpi for y in range(start + 1, end + 1)):
            raise DataError("Incomplete CPI interval")
        factor = prod(1 + self.cpi[y] / 100 for y in range(start + 1, end + 1))
        rows = []
        for code, area in AREAS.items():
            wages = self.wages[area]
            a, b = wages[start]["value"], wages[end]["value"]
            pop = self.population[code]
            x, z = pop[start]["total"], pop[end]["total"]
            rows.append(
                {
                    "region": area,
                    "ru": RECORDS[area][2],
                    "kk": RECORDS[area][1],
                    "code": code,
                    "salary_start": a,
                    "salary_end": b,
                    "nominal_pct": change(a, b),
                    "adjusted_pct": change(a, b, factor),
                    "population_start": x,
                    "population_end": z,
                    "population_pct": change(x, z),
                    "salary_status": [
                        wages[start]["observation_status"],
                        wages[end]["observation_status"],
                    ],
                }
            )
        rows.sort(key=lambda r: (r["nominal_pct"] is None, -(r["nominal_pct"] or 0)))
        national = self.wages["Kazakhstan"]
        return {
            **self._report(rows, "salary.xlsx", "pop.xlsx", "kato.xlsx", "cpi"),
            "start": start,
            "end": end,
            "national_salary_end": national[end]["value"],
            "cpi_pct": round((factor - 1) * 100, 2),
            "cpi_annual": {str(y): self.cpi[y] for y in range(start + 1, end + 1)},
            "boundary_review": start <= 2022,
            "note": "Mean monthly KZT, annual columns. National CPI adjustment is approximate, not regional purchasing power. Population at January 1. Review 2018/2022 boundary changes before comparing.",
        }
