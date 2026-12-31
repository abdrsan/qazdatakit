import json

import httpx
import pytest
from test_sdk import fixture

from qazdatakit import DataError, Kazakhstan, mcp
from qazdatakit.catalog import ENERGY_BOOK


def test_filtered_search():
    key = "finance.government_debt"
    for word in ("борышы", "долг", "debt"):
        assert key in {
            d.id
            for d in Kazakhstan.search(
                word, provider="imf", year=2020, latest_since=2025
            )
        }
    assert not Kazakhstan.search(provider="IMF", year=2026)
    assert not Kazakhstan.search(provider="IMF", geography="cities")
    assert all(x.status == "verified" for x in Kazakhstan.search(status="verified"))
    assert len(Kazakhstan.related("housing.prices")) == 2
    assert mcp.list_sources(1, 1) == mcp.search_datasets("", limit=2)[1:]
    with pytest.raises(ValueError):
        mcp.list_sources(51)
    with pytest.raises(ValueError):
        mcp.get_dataset(key, offset=-1)


@pytest.mark.parametrize(
    "mutation", ["unit", "projection-year", "dataset", "country", None]
)
def test_weo(mutation):
    key = "economy.weo_growth"
    code = "NGDP_RPCH"
    meta = {
        "label": "Real GDP growth",
        "dataset": "WEO",
        "projection-year": 2026,
        "last-modified": "2026-10-08 14:43:32",
        "unit": "Annual percent change",
        "description": "",
        "source": "World Economic Outlook (October 2026)",
    }
    if mutation:
        meta[mutation] = "invalid"
    country = "other" if mutation == "country" else "KAZ"
    doc = {
        "indicators": {code: meta},
        "values": {code: {country: {"2025": 6.5, "2026": 4.4}}},
    }
    with Kazakhstan(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=doc))
    ) as kz:
        if mutation:
            with pytest.raises(DataError):
                kz.get(key)
        else:
            frame = kz.get(key)
            assert (
                frame.date.tolist() == ["2025"]
                and frame.attrs["projection_year"] == 2026
            )


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate",
        "country",
        "unit",
        "nan",
        "duplicate_unit",
        "truncated",
        "extra",
        None,
    ],
)
def test_energy(mutation):
    book = "column,title,description,unit,source\nelectricity_generation,Total electricity generation,,terawatt-hours (TWh),\n"
    csv = "iso_code,country,year,electricity_generation\nKAZ,Kazakhstan,2025,123.69\n"
    if mutation == "duplicate_unit":
        book = book.replace("description,unit", "description,unit,unit").replace(
            ",,terawatt", ",,kg,terawatt"
        )
    if mutation == "truncated":
        book = book.rstrip(",\n")
    if mutation == "extra":
        book = book.rstrip() + ",extra"
    if mutation == "unit":
        book = book.replace("TWh", "invalid")
    if mutation == "duplicate":
        csv += csv.splitlines(True)[1]
    if mutation == "country":
        csv = csv.replace("KAZ", "invalid")
    if mutation == "nan":
        csv = csv.replace("123.69", "NaN")
    with Kazakhstan(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, text=book if str(req.url) == ENERGY_BOOK else csv
            )
        )
    ) as kz:
        if mutation:
            with pytest.raises(DataError):
                kz.get("energy.electricity_generation")
        else:
            frame = kz.get("energy.electricity_generation")
            assert frame.raw_value.tolist() == ["123.69"]


def test_archive(tmp_path):
    payload = json.loads(fixture("wb"))
    calls = []

    def serve(req):
        calls.append(req)
        return httpx.Response(200, json=payload)

    path = tmp_path / "archive.sqlite"
    with Kazakhstan(transport=httpx.MockTransport(serve), warehouse=path) as kz:
        ids = ["population"]
        v = kz.sync(ids)
        assert kz.sync(ids) == v and len(calls) == 1
        assert kz.sync(ids, max_age=0) == v and len(calls) == 2
        payload[1][0]["value"] = None
        assert kz.sync(ids, max_age=0) != v
        payload[1][0]["date"] = "bad"
        with pytest.raises(DataError):
            kz.sync(ids, max_age=0)
    with Kazakhstan(warehouse=path) as kz:
        assert len(kz.history("population")) == 2
        assert kz.local("population").value.isna().sum() == 1
        old = kz.local("population", v["population"])
        assert old.raw_value.iloc[-1] == 10650000 and str(old.value.dtype) == "Int64"
        with pytest.raises(ValueError):
            kz.local("inflation", v["population"])


def test_invalid_selections():
    with Kazakhstan() as kz:
        with pytest.raises(ValueError):
            kz.housing_change("2026-02", "2026-01")
        with pytest.raises(ValueError):
            kz.sync()


def test_pinned_panel(tmp_path):
    def serve(req):
        return httpx.Response(
            200, content=fixture("wb" if "SP.POP" in str(req.url) else "cpi")
        )

    path = tmp_path / "archive.sqlite"
    keys = ["population", "inflation"]
    with Kazakhstan(transport=httpx.MockTransport(serve), warehouse=path) as kz:
        versions = kz.sync(keys)
        expected = kz.panel(keys, 2020, 2025)

    def offline(req):
        pytest.fail("unexpected network request")

    with Kazakhstan(transport=httpx.MockTransport(offline), warehouse=path) as kz:
        replay = kz.panel(keys, 2020, 2025, versions=versions)
        assert replay.equals(expected)
        freshness = kz.validate(replay).series_freshness
        assert set(freshness) == set(keys)
        assert freshness == kz.validate(expected).series_freshness
        assert all(item.stale is None for item in freshness.values())
        with pytest.raises(ValueError):
            kz.panel(keys, 2020, 2025, versions={})


@pytest.mark.parametrize(
    "word, fuel", [("Көмір", "coal"), ("Добыча газа", "gas"), ("Oil production", "oil")]
)
def test_production_discovery(word, fuel):
    key = f"energy.{fuel}_production"
    assert key not in {d.id for d in Kazakhstan.search(word)}
    found = {d.id: d for d in Kazakhstan.search(word, include_discovered=True)}
    assert found[key].status == "discovered"
    assert found[key].live_check is None
    assert found[key].unit == "terawatt-hours (TWh)"


@pytest.mark.parametrize("policy", ["max-age=60", "no-store", "max-age=0"])
def test_energy_cache_lifetime(monkeypatch, policy):
    from qazdatakit.connectors import international

    book = "column,title,description,unit,source\nelectricity_generation,Total electricity generation,,terawatt-hours (TWh),\n"
    data = "iso_code,country,year,electricity_generation\nKAZ,Kazakhstan,2025,123.69\n"
    calls = []
    parses = []
    original = international._energy

    def parse(body):
        parses.append(len(body))
        return original(body)

    def serve(req):
        calls.append(str(req.url))
        return httpx.Response(
            200,
            text=book if str(req.url) == ENERGY_BOOK else data,
            headers={"Cache-Control": policy},
        )

    monkeypatch.setattr(international, "_energy", parse)
    for _ in range(2):
        with Kazakhstan(transport=httpx.MockTransport(serve)) as kz:
            first = kz.get("energy.electricity_generation")
            second = kz.get("energy.electricity_generation")
            assert first.equals(second)
            if policy == "max-age=60":
                assert first.attrs["requests"] == second.attrs["requests"]
            else:
                assert not kz.net.cache
        assert not kz.net.cache
    assert len(parses) == (2 if policy == "max-age=60" else 4)
    assert len(calls) == 2 * len(parses)


def test_energy_shared_files_across_indicators():
    import csv
    from io import StringIO

    datasets = [d for d in Kazakhstan.sources() if d.source == "OWID Energy"]
    assert len(datasets) == 21
    book = StringIO()
    writer = csv.writer(book)
    writer.writerow(["column", "title", "description", "unit", "source"])
    for d in datasets:
        writer.writerow([d.indicator, d.names["en"], "", d.unit, ""])
    data = StringIO()
    rows = csv.writer(data)
    rows.writerow(["iso_code", "country", "year", *(d.indicator for d in datasets)])
    rows.writerow(["KAZ", "Kazakhstan", "2025", *range(1, len(datasets) + 1)])
    calls = []

    def serve(request):
        calls.append(str(request.url))
        file = book if str(request.url) == ENERGY_BOOK else data
        return httpx.Response(
            200, text=file.getvalue(), headers={"Cache-Control": "max-age=60"}
        )

    with Kazakhstan(transport=httpx.MockTransport(serve)) as kz:
        for index, d in enumerate(datasets, 1):
            frame = kz.get(d.id)
            assert frame.value.tolist() == [index]
            assert set(frame.attrs["requests"]) == {ENERGY_BOOK, d.url}
    assert calls == [ENERGY_BOOK, datasets[0].url]
