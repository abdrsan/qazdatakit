from contextlib import ExitStack

import pytest

from qazdatakit import Kazakhstan

pytestmark = pytest.mark.live


def series_case(dataset, *args):
    marks = (
        [pytest.mark.bns]
        if Kazakhstan.describe(dataset).source == "BNS Kazakhstan"
        else []
    )
    return pytest.param(dataset, *args, marks=marks)


@pytest.mark.parametrize(
    "dataset,filters",
    [
        series_case("population", {"start": 2020}),
        series_case("inflation", {"start": 2020}),
        series_case("population_recast", {"start": 2020}),
        series_case("salary", {"start": 2020}),
        series_case("regional_population", {"region": "Алматы қаласы", "start": 2020}),
        series_case("exchange_rates", {"currency": "USD"}),
        series_case("exchange_rates", {"on": "2024-01-15", "currency": "UZS"}),
    ],
)
def test_real(dataset, filters):
    with Kazakhstan(retries=1) as kz:
        frame = kz.get(dataset, **filters)
        report = kz.validate(frame)
        print(dataset, frame.iloc[-1].to_dict(), report)
        assert not frame.empty and frame.value.notna().any()
        assert set(report.issues) <= {"future_period"}


@pytest.fixture(scope="module")
def publisher_clients():
    # Start each deadline on first use so slow publishers cannot starve others.
    with ExitStack() as stack:
        clients = {}

        def client(dataset):
            source = Kazakhstan.describe(dataset).source
            if source not in clients:
                kz = stack.enter_context(Kazakhstan(retries=2, batch_budget=900))
                stack.enter_context(kz.net.batch())
                clients[source] = kz
            return clients[source]

        yield client


@pytest.mark.parametrize(
    "dataset", [series_case(d.id) for d in Kazakhstan.sources() if "." in d.id]
)
def test_catalog_live(dataset, publisher_clients):
    frame = publisher_clients(dataset).get(dataset)
    assert frame.attrs["requests"] and frame.value.notna().any()
    assert not frame.duplicated(["region", "date"]).any()
    if frame.attrs["source"] == "World Bank WDI":
        assert frame.attrs["full_history"]


@pytest.mark.bns
def test_live_panel_quality_and_raw_dates(publisher_clients, tmp_path):
    """Compare current publisher rows with the panel. Allow upstream corrections."""
    import json

    import pandas as pd

    from qazdatakit.output import export

    key = "labor.regional_unemployment"
    catalog_client = publisher_clients(key)
    source = catalog_client.get(key)
    national = source.loc[(source.region == "Kazakhstan") & (source.date == "2019")]
    panel = catalog_client.panel([key, "labor.employed"], 2019, 2019)
    assert len(national) == 1 and panel[key].iloc[0] == national.value.iloc[0]
    expected = {
        flag["id"]
        for flag in source.attrs.get("quality_flags", [])
        if flag["date"] == "2019" and flag["region"] == "Kazakhstan"
    }
    assert {flag["id"] for flag in panel.attrs.get("quality_flags", [])} == expected
    assert catalog_client.validate(panel).issues.get("quality_flags", 0) == len(
        expected
    )
    path = tmp_path / "labour.parquet"
    export(source, path)
    restored = pd.read_parquet(path)
    dates = restored.raw_date
    if "raw_date" in restored.attrs.get("raw_encodings", {}):
        dates = dates.map(json.loads)
    assert dates.tolist() == source.raw_date.tolist()


def bns_case(*args):
    return pytest.param(*args, marks=pytest.mark.bns)


@pytest.mark.parametrize(
    "name,args,expected",
    [
        bns_case(
            "housing_change",
            {"base": "2026-01", "end": "2026-11"},
            "housing.rent_pct",
        ),
        (
            "annual_panel",
            {
                "ids": [
                    "energy.electricity_generation",
                    "finance.government_debt",
                ],
                "start": 2025,
                "end": 2025,
            },
            "projection_year",
        ),
        (
            "get_dataset",
            {"dataset_id": "finance.deposits", "region": "Almaty"},
            "2026-12-01",
        ),
        bns_case(
            "annual_panel",
            {
                "ids": ["energy.primary", "labor.employed", "trade.exports"],
                "start": 2022,
                "end": 2022,
            },
            "6753",
        ),
        bns_case(
            "annual_panel",
            {
                "ids": ["housing.prices", "housing.rent"],
                "start": 2026,
                "end": 2026,
                "regional": True,
            },
            "6226",
        ),
    ],
)
def test_live_stdio(name, args, expected, qazdata_command):
    import asyncio

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def run():
        params = StdioServerParameters(command=qazdata_command, args=["mcp"])
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            response = await session.call_tool(name, args)
            assert not response.isError and expected in str(response.content)

    asyncio.run(run())


@pytest.mark.bns
def test_regional_panels():
    with Kazakhstan() as kz:
        labour = kz.panel(
            ["labor.employed", "labor.regional_unemployment"], 2025, 2025, regional=True
        )
        assert labour["labor.employed"].count() == 20
        prices = kz.panel(["housing.prices", "housing.rent"], 2026, 2026, regional=True)
        assert (
            len(prices) == 220
            and prices.set_index(["region", "date"]).loc[
                ("Almaty", "2026-11"), "housing.rent"
            ]
            == 6226
        )


def test_hdx_metadata():
    import runpy
    from pathlib import Path

    collect = runpy.run_path(
        str(Path(__file__).parents[1] / "scripts" / "hdx_catalog.py")
    )["collect"]
    with Kazakhstan(timeout=35) as kz:
        entries = collect(kz.net.read)
    assert entries and all(x["id"].startswith("hdx.") for x in entries)


@pytest.mark.bns
def test_housing_change():
    with Kazakhstan() as kz:
        f = kz.housing_change()
        assert len(f) == 20
        row = f.set_index("region").loc["Almaty"]
        assert row["housing.rent_pct"] == pytest.approx(100 * (6226 / 5976 - 1))


def test_international_archive(tmp_path):
    with Kazakhstan(warehouse=tmp_path / "live.sqlite") as kz:
        keys = ["energy.electricity_generation", "finance.government_debt"]
        versions = kz.sync(keys)
        for key in keys:
            assert kz.local(key, versions[key]).equals(kz.get(key))
        panel = kz.panel(keys, 2024, 2025)
        assert panel[keys].count().min() == 2
        assert kz.panel(keys, 2024, 2025, versions=versions).equals(panel)


def test_catalog_metadata():
    import runpy
    from pathlib import Path

    compare = runpy.run_path(
        str(Path(__file__).parents[1] / "scripts" / "catalog_drift.py")
    )["compare"]
    with Kazakhstan() as kz:
        assert all(not x["absent"] and not x["changed"] for x in compare(kz).values())


def test_energy_production_candidates():
    from qazdatakit.catalog import CANDIDATES
    from qazdatakit.connectors.international import annual

    with Kazakhstan(retries=1) as kz:
        for fuel in ("coal", "gas", "oil"):
            rows, _, meta = annual(kz.net, CANDIDATES[f"energy.{fuel}_production"])
            years = {int(r["date"]) for r in rows if r["value"] is not None}
            assert set(range(1985, 2025)) <= years
            assert meta["credits"]
