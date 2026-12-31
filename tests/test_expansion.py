import json
from io import BytesIO

import httpx
import openpyxl
import pandas as pd
import pytest

from qazdatakit import DataError, Kazakhstan
from qazdatakit.catalog import CANDIDATES, CATALOG, HOUSING
from qazdatakit.connectors.regional import CITIES, HOUSING_MONTHS
from qazdatakit.geography import RECORDS
from qazdatakit.output import export


def client(payload):
    return Kazakhstan(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=payload))
    )


def sheet_bytes(book):
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def test_search_and_discovery():
    assert not set(CATALOG) & set(CANDIDATES)
    for query, key in [
        ("недвижимость", "housing.prices"),
        ("халық", "population"),
        ("unemployment", "labor.regional_unemployment"),
    ]:
        assert key in {d.id for d in Kazakhstan.search(query)}
    assert (
        Kazakhstan.search("hdx.cod-ab-kaz", include_discovered=True)[0].status
        == "verified"
    )
    with pytest.raises(ValueError):
        Kazakhstan.describe("hdx.cod-ab-kaz")


@pytest.mark.parametrize("mutation", ["country", "unit", "note", "duplicate", "valid"])
def test_profile(mutation):
    html = """<tr><td class='countrytable'>Kazakhstan</td></tr>
    <tr><td></td><td>2015</td><td>2020</td><td>2025</td></tr>
    <tr><td>Energy production, primary (Petajoules)</td><td>...</td><td>10</td><td>1 200<sup>o</sup></td></tr>
    <tr><td>o</td><td></td><td>2022</td></tr>"""
    if mutation == "duplicate":
        html += html
    html = html.replace(
        {"note": "2022", "unit": "Petajoules", "country": "Kazakhstan"}.get(
            mutation, "unused"
        ),
        "invalid",
    )
    with client(html.encode()) as kz:
        if mutation != "valid":
            with pytest.raises(DataError):
                kz.get("energy.primary")
            return
        frame = kz.get("energy.primary")
        assert frame.date.tolist() == ["2015", "2020", "2022"]
        assert (
            frame.raw_date.iloc[-1] == "2025"
            and frame.value.iloc[-1] == 1200
            and pd.isna(frame.value.iloc[0])
        )


@pytest.mark.parametrize("cell", ["A1", "D2", "B3", "A6", None])
def test_city_contract(cell, tmp_path, monkeypatch):
    from unittest.mock import Mock

    from qazdatakit.connectors import regional

    opened = Mock(wraps=regional.load_workbook)
    monkeypatch.setattr(regional, "load_workbook", opened)
    book = openpyxl.Workbook()
    s = book.active
    s.title = "2"
    s["A1"] = "2. Средние цены на рынке жилья в Республике Казахстан в ноябре 2026 года"
    s["D2"] = "в теңге за 1 кв.метр"
    s.append([None, *[v[1] for v in HOUSING.values()]])
    for name in ["Республика Казахстан", *CITIES]:
        s.append([name, 30, 20, 10])
    if cell:
        s[cell] = "unexpected"

    def serve(req):
        i = list(CATALOG["housing.rent"].releases.values()).index(str(req.url))
        if cell != "A1":
            s["A1"] = (
                f"2. Средние цены на рынке жилья в Республике Казахстан в {HOUSING_MONTHS[i]} 2026 года"
            )
        return httpx.Response(200, content=sheet_bytes(book))

    path = tmp_path / "cities.sqlite"
    with Kazakhstan(transport=httpx.MockTransport(serve), warehouse=path) as kz:
        if cell:
            with pytest.raises(DataError):
                kz.get("housing.rent")
            return
        prices = kz.panel(["housing.rent", "housing.prices"], 2026, 2026, regional=True)
        assert opened.call_count == 11
        assert len(prices) == 220 and set(prices["housing.rent"]) == {10}
        assert (
            kz.get("housing.prices", region="Алматы").region.tolist() == ["Almaty"] * 11
        )
        with pytest.raises(ValueError):
            kz.get("housing.prices", region="Almaty Region")
        expected = kz.housing_change()
        pins = kz.sync(list(HOUSING))
        # A publisher revision under the same URL must invalidate the extracted table.
        s["D6"] = 15
        kz.net.cache.clear()
        revised = kz.get("housing.rent", region="Алматы")
        assert revised.value.tolist() == [15] * 11
        s["D2"] = "unexpected"
        kz.net.cache.clear()
        with pytest.raises(DataError, match="units"):
            kz.get("housing.rent")

    def offline(req):
        pytest.fail("Unexpected request during city replay")

    with Kazakhstan(warehouse=path, transport=httpx.MockTransport(offline)) as kz:
        assert kz.housing_change(versions=pins).equals(expected)
        with pytest.raises(ValueError, match="Pin every"):
            kz.housing_change(versions={"housing.rent": pins["housing.rent"]})


@pytest.mark.parametrize("mutation", ["unit", "year", "sex", "valid"])
def test_labour_headers(mutation, tmp_path):
    from datetime import datetime

    book = openpyxl.Workbook()
    m = book.active
    m.title = "Метаданные"
    for key, value in {
        "B2": 25160101,
        "B3": "Уровень безработицы",
        "B4": "Процент",
        "B6": "С 2001 года",
        "B16": datetime(2026, 3, 30),
    }.items():
        m[key] = value
    s = book.create_sheet("Показатель")
    s["B2"] = "в процентах"
    for j in range(25):
        col = 2 + j * 3
        s.merge_cells(start_row=3, end_row=3, start_column=col, end_column=col + 2)
        s.cell(3, col, 2001 + j)
        for offset, name in enumerate(["всего", "мужчины", "женщины"]):
            s.cell(4, col + offset, name)
    for name in ["Kazakhstan", "South Kazakhstan", *RECORDS]:
        s.append([name, "-", 1, 2] + [3, 4, 5] * 24)
    if mutation != "valid":
        s[{"unit": "B2", "year": "B3", "sex": "B4"}[mutation]] = "bad"
    with client(sheet_bytes(book)) as kz:
        if mutation != "valid":
            with pytest.raises(DataError):
                kz.get("labor.regional_unemployment")
            return
        df = kz.get("labor.regional_unemployment", region="Almaty")
        assert len(df) == 25 and pd.isna(df.value.iloc[0]) and df.value.iloc[1] == 3
        path = tmp_path / "test.parquet"
        export(df, path)
        assert json.loads(pd.read_parquet(path).raw_value.iloc[0]) == "-"


def test_incompatible():
    with client(b"invalid") as kz:
        with pytest.raises(DataError):
            kz.get("finance.deposits")
        with pytest.raises(ValueError):
            kz.panel(["housing.rent", "labor.employed"], 2025, 2026, regional=True)
        with pytest.raises(ValueError):
            kz.panel(["finance.deposits", "trade.exports"], 2025, 2026)


@pytest.mark.parametrize("mutation", ["scope", "month", "duplicate", "valid"])
def test_deposit_contract(mutation):
    from qazdatakit.connectors.regional import MONTHS

    book = openpyxl.Workbook()
    book.remove(book.active)
    for i, month in enumerate(MONTHS, 1):
        s = book.create_sheet(f"1.{i:02}.2026")
        s["A1"] = f"Вклады* в банках в региональном разрезе на 1 {month} 2026г."
        s["O3"] = "млн. теңге"
        s["A4"] = "Области"
        s["B4"] = "Всего"
        s["A8"] = "Всего по республике"
        s["B8"] = 20
        for row, name in enumerate(RECORDS, 10):
            s.cell(row, 1, name)
            s.cell(row, 2, 1)
        s["A31"] = "* без учета текущих счетов и счетов нерезидентов"
    if mutation == "scope":
        s["A31"] = "changed"
    if mutation == "month":
        s.title = "2.12.2026"
    if mutation == "duplicate":
        s["A10"] = "Almaty"
    with client(sheet_bytes(book)) as kz:
        if mutation != "valid":
            with pytest.raises(DataError):
                kz.get("finance.deposits")
            return
        f = kz.get("finance.deposits", region="Алматы қаласы")
        assert len(f) == 12 and f.date.iloc[-1] == "2026-12-01"
        assert set(f.kato_current) == {"750000000"}


def test_catalog_evidence():
    assert all(d.live_check and d.live_check["numeric"] > 0 for d in CATALOG.values())
    assert all(d.live_check is None for d in CANDIDATES.values())
