"""Reviewed publisher profiles. Unknown layouts must not silently shift columns."""

import re
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from typing import Any

from openpyxl import load_workbook

from ..catalog import DEPOSITS, HOUSING, DataError, Dataset
from ..geography import EDITION, RECORDS, current_kato
from ..normalization import iso, number, region
from .public import Rows
from .workbooks import check_workbook, salary_area

CITIES = [
    "Астана",
    "Алматы",
    "Шымкент",
    "Актау",
    "Актобе",
    "Атырау",
    "Жезказган",
    "Кокшетау",
    "Караганда",
    "Конаев",
    "Костанай",
    "Кызылорда",
    "Уральск",
    "Усть-Каменогорск",
    "Павлодар",
    "Петропавловск",
    "Семей",
    "Талдыкорган",
    "Тараз",
    "Туркестан",
]
# City-only variants must never extend the regional alias registry.
_CITY_NAMES = {
    "aktobe": "Актобе",
    "ақтөбе": "Актобе",
    "kostanay": "Костанай",
    "қостанай": "Костанай",
    **{name.casefold(): name for name in CITIES},
}


def housing_city(label: str) -> str:
    name = label.strip().casefold().removesuffix(" қаласы").strip()
    city = _CITY_NAMES.get(name, name)
    resolved = region(city) or city
    if resolved not in ("Kazakhstan", "Astana", "Almaty", "Shymkent", *CITIES):
        raise ValueError("Use a city in the housing release: " + ", ".join(CITIES))
    return resolved


MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
Table = list[tuple[Any, ...]]


def require(ok: bool, message: str) -> None:
    if not ok:
        raise DataError(message)


def label(raw: str) -> str | None:
    name = re.sub(r"\d+\)$", "", raw.strip()).strip()
    for prefix, full in zip(
        "ЗЮСВ", ["Западно", "Южно", "Северо", "Восточно"], strict=True
    ):
        name = name.replace(prefix + "-Казахстанская", full + "-Казахстанская")
    return salary_area(name)


def observation(
    area: str,
    raw_area: str,
    period: str,
    header: Any,
    raw: Any,
    sheet: str,
    city: bool = False,
) -> dict[str, Any]:
    value = None if raw in (None, "-", "...", "х") else number(raw)
    require(value is None or value >= 0, "Negative regional value")
    return {
        "date": period,
        "region": area,
        "raw_region": raw_area,
        "raw_date": header,
        "raw_value": raw,
        "value": None if value is None else float(value),
        "sheet": sheet,
        "geography_level": "country"
        if area == "Kazakhstan"
        else "city"
        if city
        else "region",
        "kato_current": None if city else current_kato(area),
        "observation_status": "reported"
        if value is not None
        else "missing or inapplicable",
    }


def deposits(book: Any, meta: dict[str, Any]) -> Rows:
    rows: Rows = []
    dates = set()
    for sheet in book.sheetnames:
        day = iso(sheet)
        dates.add(day)
        month = int(day[5:7])
        t = list(book[sheet].iter_rows(max_row=34, max_col=16, values_only=True))
        require(
            t[0][0].rstrip("* ")
            == f"Вклады* в банках в региональном разрезе на 1 {MONTHS[month - 1]} 2026г."
            and t[2][14] == "млн. теңге"
            and t[3][:2] == ("Области", "Всего")
            and t[7][0] == "Всего по республике"
            and t[30][0] == "* без учета текущих счетов и счетов нерезидентов",
            "Deposit date, unit or scope changed",
        )
        meta["notes"][sheet] = [r[0] for r in t[30:] if r[0]]
        seen = set()
        for r in [t[7], *t[9:29]]:
            area = "Kazakhstan" if r[0] == t[7][0] else label(r[0])
            if not area or area in seen:
                raise DataError("Unknown or duplicate deposit region")
            seen.add(area)
            rows.append(observation(area, r[0], day, t[0][0], r[1], sheet))
        require(seen == set(RECORDS) | {"Kazakhstan"}, "Missing deposit regions")
    require(
        len(book.sheetnames) == 12
        and dates == {f"2026-{i:02}-01" for i in range(1, 13)},
        "Unexpected deposit months",
    )
    return rows


HOUSING_MONTHS = [
    "январе",
    "феврале",
    "марте",
    "апреле",
    "мае",
    "июне",
    "июле",
    "августе",
    "сентябре",
    "октябре",
    "ноябре",
]


HousingCache = dict[str, tuple[bytes, Table]]


def housing(t: Table, d: Dataset, period: str) -> Rows:
    month = HOUSING_MONTHS[int(period[-2:]) - 1]
    require(
        " ".join(t[0][0].split())
        == f"2. Средние цены на рынке жилья в Республике Казахстан в {month} 2026 года"
        and t[1][3] in ("в теңге за 1 кв.метр", "в тенге за 1 кв.метр")
        and t[2][1:] == tuple(v[1] for v in HOUSING.values()),
        "Housing month, columns or units changed",
    )
    col = t[2].index(d.indicator)
    require(
        {r[0] for r in t[3:24]} == set(CITIES) | {"Республика Казахстан"}
        and (len(t) == 24 or not t[24][0]),
        "City coverage changed",
    )
    return [
        observation(region(r[0]) or r[0], r[0], period, t[0][0], r[col], "2", True)
        for r in t[3:24]
    ]


def labour(book: Any, d: Dataset, meta: dict[str, Any]) -> Rows:
    m = book["Метаданные"]
    require(
        str(m["B2"].value) == d.indicator
        and m["B3"].value.strip().startswith(d.names["ru"])
        and m["B4"].value.lower() == ("процент" if d.unit == "%" else "человек")
        and m["B6"].value.strip() == "С 2001 года",
        "Labour definition changed",
    )
    meta["metadata_note"] = m["B11"].value
    meta["workbook_updated"] = datetime.date(m["B16"].value).isoformat()
    sheet = "Показатель"
    t: Table = list(book[sheet].iter_rows(max_row=310, max_col=80, values_only=True))
    (i,) = [i for i, r in enumerate(t[:8]) if r[1] == 2001]
    require(
        ("в процентах" if d.unit == "%" else "тысяч человек") in t[i - 1],
        "Display scale changed",
    )
    split = d.id == "labor.regional_unemployment"
    step = 3 if split else 1
    cols = list(range(1, 76 if split else 26, step))
    for year, j in enumerate(cols, 2001):
        require(
            t[i][j] == year or (year == 2015 and t[i][j] == "20152)"),
            "Unexpected annual header",
        )
        if split:
            require(
                t[i + 1][j : j + 3] == ("всего", "мужчины", "женщины")
                and t[i][j + 1 : j + 3] == (None, None),
                "Unexpected sex dimension",
            )
    require(not any(t[i][cols[-1] + step :]), "Review new labour periods")
    meta["notes"][sheet] = [r[0] for r in t if re.match(r"^\d+\)", str(r[0]))]
    rows: Rows = []
    seen = set()
    for r in t[i + step // 2 + 1 :]:
        if not r[0]:
            continue
        raw = str(r[0]).strip()
        if split and raw == "г.Шымкент":
            meta["historical_subregion"] = {
                "label": raw,
                "totals": [r[j] for j in cols],
                "parent": "South Kazakhstan",
            }
            continue
        area = label(raw)
        if not area:
            continue
        require(area not in seen, "Ambiguous labour area")
        seen.add(area)
        for year, j in enumerate(cols, 2001):
            row = observation(area, r[0], str(year), t[i][j], r[j], sheet)
            if d.unit == "%":
                require(row["value"] is None or row["value"] <= 100, "Invalid rate")
            rows.append(row)
    require(
        seen == set(RECORDS) | {"Kazakhstan", "South Kazakhstan"},
        "Labour coverage changed",
    )
    return rows


def _open_book(data: bytes) -> Any:
    stream = BytesIO(data)
    check_workbook(stream)
    return load_workbook(stream, read_only=True, data_only=True, keep_links=False)


def parse_regional(
    data: bytes,
    d: Dataset,
    period: str = "",
    *,
    housing_cache: HousingCache | None = None,
) -> tuple[Rows, dict[str, Any]]:
    meta: dict[str, Any] = {
        "notes": {},
        "kato_edition": EDITION,
        "kato_scope": "Current label lookup only. No historical validity inferred.",
    }
    try:
        if d.id in HOUSING:
            digest = sha256(data).digest()
            cached = housing_cache.get(period) if housing_cache is not None else None
            if cached is not None and cached[0] == digest:
                table = cached[1]
            else:
                with closing(_open_book(data)) as book:
                    table = list(
                        book["2"].iter_rows(max_row=25, max_col=4, values_only=True)
                    )
            rows = housing(table, d, period)
            for row in rows:
                row["source_url"] = d.releases[period]
            if housing_cache is not None:
                housing_cache[period] = (digest, table)
        else:
            with closing(_open_book(data)) as book:
                rows = (
                    deposits(book, meta) if d.id == DEPOSITS else labour(book, d, meta)
                )
        return rows, meta
    except DataError:
        raise
    except Exception as exc:
        raise DataError(f"Workbook contract failed for {d.id}") from exc
