"""Public boundaries reproduced during release review. No publisher access."""

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pandas as pd
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from qazdatakit import DataError, Kazakhstan, cli, validate
from qazdatakit.output import export, result
from qazdatakit.quality import apply_flags
from qazdatakit.warehouse import Warehouse

RATE = "labor.regional_unemployment"
IDS = [RATE, "labor.employed"]


@pytest.fixture
def labour(tmp_path):
    store = Warehouse(tmp_path / "labour.sqlite")
    store.initialize()
    pins = {}
    for key in IDS:
        f = pd.DataFrame(
            {
                "date": ["2023", "2019", "2019", "2025", "2023"],
                "region": [
                    "East Kazakhstan",
                    "Almaty",
                    "Kazakhstan",
                    "Kazakhstan",
                    "Almaty",
                ],
                "geography_level": ["region", "region", "country", "country", "region"],
                "kato_current": ["630000000", "750000000", None, None, "750000000"],
                "value": [3.4, 1.0, 3.6, 4.0, 1.5] if key == RATE else [1.0] * 5,
            }
        )
        f.attrs.update(
            id=key, retrieved_at=datetime.now(UTC).isoformat(), source_updated=None
        )
        pins[key] = store.save(apply_flags(f, "warn"))
    return store, pins


def test_panel_flags_after_alignment(labour, monkeypatch, capsys):
    store, pins = labour
    with Kazakhstan(warehouse=store.path) as kz:
        panel = kz.panel(IDS, 2018, 2019, versions=pins)
        page = result(panel, limit=1)
        assert page["quality"]["issues"]["quality_flags"] == 1
        flags = panel.attrs["quality_flags"]
        assert flags == panel.attrs["series"][RATE]["quality_flags"]
        assert flags[0]["id"] == "KI-001" and flags[0]["rows"] == [1]
        assert (
            "quality_flags"
            not in kz.panel(IDS, 2025, 2025, versions=pins).attrs["series"][RATE]
        )
        regions = kz.panel(IDS, 2019, 2023, regional=True, versions=pins)
        assert [(x["id"], x["rows"]) for x in regions.attrs["quality_flags"]] == [
            ("KI-002", [2])
        ]
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "qazdata",
            "panel",
            "2019",
            "2019",
            *IDS,
            "--warehouse",
            str(store.path),
            "--versions",
            json.dumps(pins),
        ],
    )
    assert cli.main() == 0
    report = json.loads(capsys.readouterr().out)["quality"]
    assert not report["ok"] and report["issues"] == {"quality_flags": 1}


def test_strict_only_selected_keys_and_cached_sync(labour):
    store, pins = labour
    with Kazakhstan(quality="strict", warehouse=store.path) as kz:
        assert len(kz.panel(IDS, 2025, 2025, versions=pins)) == 1
        assert len(kz.panel(IDS, 2019, 2019, regional=True, versions=pins)) == 1
        with pytest.raises(DataError, match="KI-001"):
            kz.panel(IDS, 2019, 2019, versions=pins)
        with pytest.raises(DataError, match="KI-002"):
            kz.panel(IDS, 2023, 2023, regional=True, versions=pins)
        with pytest.raises(DataError, match="KI-001"):
            kz.sync([RATE])
        assert kz.quality == "strict"


def test_raw_replay_ignores_legacy_annotations(labour):
    store, pins = labour
    frame = store.read(RATE, pins[RATE])
    assert "quality_flags" not in frame.attrs
    frame.attrs["quality_flags"] = [{"id": "stale"}]
    assert "quality_flags" not in apply_flags(frame, "raw").attrs
    with Kazakhstan(quality="raw", warehouse=store.path) as kz:
        assert "quality_flags" not in kz.local(RATE).attrs
        assert "quality_flags" not in kz.panel(IDS, 2019, 2019, versions=pins).attrs


def test_mixed_raw_columns_roundtrip(tmp_path):
    f = pd.DataFrame(
        {
            "raw_date": [2014, "20152)", 2016],
            "raw_value": [1.0, "-", None],
            "value": [1.0, None, None],
        }
    )
    path = tmp_path / "mixed.parquet"
    export(f, path)
    z = pd.read_parquet(path)
    meta = json.loads(Path(str(path) + ".meta.json").read_text(encoding="utf-8"))
    assert (
        z.attrs["raw_encodings"]
        == meta["raw_encodings"]
        == dict.fromkeys(["raw_date", "raw_value"], "JSON scalar")
    )
    assert z.attrs["raw_encoding"] == "JSON scalar"
    for name in meta["raw_encodings"]:
        restored = [None if pd.isna(v) else json.loads(v) for v in z[name]]
        assert restored == f[name].tolist()
        assert list(map(type, restored)) == list(map(type, f[name]))
    assert not f.attrs


@pytest.mark.parametrize("year", [True, 2020.5, "2024"])
def test_year_types_before_io(year):
    with Kazakhstan(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected I/O"))
    ) as kz:
        for arg in ("start", "end"):
            with pytest.raises(ValueError):
                kz.get("population", **{arg: year})
        with pytest.raises(ValueError):
            kz.search(year=year)
        with pytest.raises(ValueError):
            kz.panel(IDS, year, 2025)


@pytest.mark.parametrize("date", ["+024", " 024", "2020-W01-1", "2023-02-29"])
def test_canonical_dates(date):
    assert validate(pd.DataFrame({"date": [date]})).issues == {"invalid_date": 1}


@pytest.mark.parametrize("enabled", [False, True])
def test_stdio_snapshot_permission_and_panel(
    qazdata_command, labour, tmp_path, enabled
):
    store, pins = labour

    async def run():
        params = StdioServerParameters(
            command=qazdata_command,
            args=["mcp", "--warehouse", str(store.path)]
            + (["--snapshots"] if enabled else []),
            env={"QAZDATAKIT_ATLAS_ROOT": str(tmp_path)},
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            for name, kwargs in [
                ("search_kato", {"query": "Алматы"}),
                ("district_population", {"code": "751410000"}),
                ("compare_regions", {"start": 2024, "end": 2025}),
            ]:
                answer = await session.call_tool(name, kwargs)
                assert answer.isError
                assert ("Atlas snapshot" if enabled else "--snapshots") in str(
                    answer.content
                )
            response = await session.call_tool(
                "annual_panel",
                {"ids": IDS, "start": 2019, "end": 2019, "versions": pins},
            )
            assert not response.isError
            assert response.structuredContent["quality"]["issues"] == {
                "quality_flags": 1
            }
            invalid = await session.call_tool("get_population", {"start": True})
            assert invalid.isError

    asyncio.run(run())


@pytest.mark.parametrize("regional,issue", [(False, "KI-001"), (True, "KI-002")])
def test_panel_csv_revalidation(labour, tmp_path, monkeypatch, capsys, regional, issue):
    store, pins = labour
    with Kazakhstan(warehouse=store.path) as kz:
        panel = kz.panel(IDS, 2019, 2023, regional=regional, versions=pins)
    path = tmp_path / "panel.csv"
    export(panel, path)
    sidecar = Path(str(path) + ".meta.json")
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    meta.pop("quality_flags", None)
    meta["series"][RATE].pop("quality_flags", None)
    sidecar.write_text(json.dumps(meta), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["qazdata", "validate", str(path)])
    assert cli.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["scope"] == "panel"
    assert not report["ok"]
    assert [flag["id"] for flag in report["quality_flags"]] == [issue]
    assert "non_unique" not in report["issues"]
    legacy = dict(meta)
    del legacy["csv_digest"]
    sidecar.write_text(json.dumps(legacy), encoding="utf-8")
    assert cli.main() == 2
    assert "Re-export" in capsys.readouterr().err
    del meta["series"][RATE]
    sidecar.write_text(json.dumps(meta), encoding="utf-8")
    assert cli.main() == 2
    assert "metadata" in capsys.readouterr().err.lower()


def test_panel_csv_numeric_rules(tmp_path, monkeypatch, capsys):
    panel = pd.DataFrame({"date": ["2020"], "population": [-1], "inflation": [-1]})
    panel.attrs.update(series={"population": {}, "inflation": {}}, frequency="annual")
    path = tmp_path / "panel.csv"
    export(panel, path)
    monkeypatch.setattr(sys, "argv", ["qazdata", "validate", str(path)])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["issues"] == {
        "non_positive.population": 1
    }
    path.write_bytes(path.read_bytes() + b"\n")
    assert cli.main() == 2
    assert "metadata" in capsys.readouterr().err.lower()


def test_panel_region_freshness(labour):
    store, pins = labour
    with Kazakhstan(warehouse=store.path) as kz:
        panel = kz.panel(IDS, 2019, 2023, regional=True, versions=pins)
    panel.loc[(panel.region == "Almaty") & (panel.date == "2023"), RATE] = None
    panel.loc[panel.region == "East Kazakhstan", IDS[1]] = None
    report = validate(panel, today=datetime(2024, 1, 1).date(), max_age_days=30)
    rate = report.series_freshness[RATE]
    assert rate.stale is False
    assert rate.regions["Almaty"].latest_value_period == "2019"
    assert rate.regions["Almaty"].stale is True
    assert report.issues[f"stale_groups.{RATE}"] == 1
    assert report.issues[f"groups_without_values.{IDS[1]}"] == 1
    assert report.series_freshness[IDS[1]].regions["East Kazakhstan"].stale is None


def test_panel_region_response_budget(monkeypatch):
    from qazdatakit import mcp

    panel = pd.DataFrame(
        [(str(year), f"Region {i}") for year in range(2001, 2026) for i in range(24)],
        columns=["date", "region"],
    )
    ids = [f"indicator_{i}" for i in range(12)]
    for key in ids:
        panel[key] = 1.5
    panel.attrs.update(
        series={key: {} for key in ids}, frequency="annual", geography="regional"
    )
    monkeypatch.setattr(Kazakhstan, "panel", lambda *args, **kwargs: panel)
    page = mcp.annual_panel(ids, 2001, 2025, regional=True)
    assert len(page["rows"]) == 500
    assert (
        page["quality"]["series_freshness"][ids[-1]]["regions"]["Region 23"][
            "latest_value_period"
        ]
        == "2025"
    )
    monkeypatch.setattr(
        mcp,
        "_MAX_RESPONSE_BYTES",
        len(json.dumps(page, ensure_ascii=False).encode()) - 1,
    )
    with pytest.raises(ValueError, match="exceeds"):
        mcp.annual_panel(ids, 2001, 2025, regional=True)
