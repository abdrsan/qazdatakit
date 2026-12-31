"""Archive replay contracts use temporary files and offline fixtures only."""

import asyncio
import json
import runpy
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import httpx
import pandas as pd
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_sdk import fixture

from qazdatakit import DataError, Kazakhstan, cli, mcp

IDS = ["population", "inflation"]


@pytest.fixture
def saved(tmp_path):
    # Exercise URI escaping on both platforms. Windows forbids literal '?'.
    name = "research #1%3F.sqlite" if sys.platform == "win32" else "research #1?.sqlite"
    path = tmp_path / name
    wb = json.loads(fixture("wb"))

    def serve(req):
        if "SP.POP" in str(req.url):
            return httpx.Response(200, json=wb)
        return httpx.Response(200, content=fixture("cpi"))

    with Kazakhstan(warehouse=path, transport=httpx.MockTransport(serve)) as kz:
        pins = kz.sync(IDS)
        wb[1][0]["value"] = None
        wb[1][-1]["date"] = "1959"
        revised = kz.sync(["population"], max_age=0)["population"]
        wb[0]["lastupdated"] = "2026-12-17"
        metadata = kz.sync(["population"], max_age=0)["population"]
    return path, pins, revised, metadata


def test_row_and_metadata_revisions(saved):
    path, pins, rev, meta = saved
    with Kazakhstan(warehouse=path) as kz:
        changes = kz.revisions("population", pins["population"], rev, limit=1, offset=2)
        assert changes["counts"] == {"added": 1, "removed": 1, "changed": 1}
        assert changes["total"] == 3 and len(changes["rows"]) == 1
        row = changes["rows"][0]
        assert row["date"] == "2025" and row["region"] == "Kazakhstan"
        assert row["changed_fields"] == ["raw_value", "value"]
        assert (
            changes["captures"]["before"]["digest"]
            == kz.local("population", pins["population"]).attrs["digest"]
        )
        assert row["before"]["raw_value"] == 10650000 and row["after"]["value"] is None
        summary = kz.revisions("population", rev, meta)
        assert summary["total"] == 0 and summary["metadata_changed"] == [
            "source_updated"
        ]
        with pytest.raises(ValueError):
            kz.revisions("population", pins["inflation"], rev)
        with pytest.raises(ValueError):
            kz.revisions("population", meta, rev)
        for bad in (True, 0, 2**63, 1.5):
            with pytest.raises(ValueError):
                kz.local("population", bad)


def test_missing_and_damaged_archive(tmp_path, saved):
    absent = tmp_path / "no" / "new.sqlite"
    with Kazakhstan(warehouse=absent) as kz, pytest.raises(ValueError):
        kz.history("population")
    assert not absent.parent.exists()
    path, pins, *_ = saved
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "DELETE FROM observations WHERE version=? AND position=1",
            (pins["population"],),
        )
    with Kazakhstan(warehouse=path) as kz, pytest.raises(DataError, match="digest"):
        kz.panel(IDS, 2024, 2025, versions=pins)


def test_cli_replay(saved, monkeypatch, capsys):
    path, pins, rev, _ = saved
    original = path.read_bytes()

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["qazdata", *map(str, args)])
        status = cli.main()
        streams = capsys.readouterr()
        return status, json.loads(streams.err or streams.out)

    cmd = ["panel", 2024, 2025, *IDS, "--warehouse", path]
    status, page = run(*cmd, "--versions", json.dumps(pins), "--offset", 1)
    assert status == 0 and page["rows"][0]["population"] == 10650000
    assert page["metadata"]["series"]["population"]["mode"] == "warehouse"
    assert run("history", path, "population")[1][-1]["version"] == pins["population"]
    assert (
        run("local", path, "population", "--version", rev)[1]["metadata"]["version"]
        == rev
    )
    assert (
        run("revisions", path, "population", pins["population"], rev)[1]["total"] == 3
    )
    assert run(*cmd)[0] == 2
    assert run(*cmd[:-2], "--versions", json.dumps(pins))[0] == 2
    for invalid in (
        "null",
        "[]",
        "{}",
        '{"population":1,"population":2}',
        '{"population":true}',
    ):
        assert run(*cmd, "--versions", invalid)[0] == 2
    assert run(*cmd, "--versions", json.dumps(pins), "--snapshot")[0] == 2
    assert path.read_bytes() == original


def test_archive_disabled_by_default():
    with pytest.raises(ValueError, match="startup"):
        mcp.annual_panel(IDS, 2024, 2025, versions={})
    with pytest.raises(ValueError, match="startup"):
        mcp.housing_change("2026-01", "2026-11", versions={})


def test_stdio_archive(saved, qazdata_command):
    path, pins, rev, _ = saved
    original = path.read_bytes()

    async def run():
        params = StdioServerParameters(
            command=qazdata_command,
            args=["mcp", "--warehouse", str(path)],
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = {t.name: t.inputSchema for t in (await session.list_tools()).tools}
            assert {t for t in tools if t.startswith("archive_")} == {
                "archive_history",
                "archive_labour_check",
                "archive_verify",
                "archive_dataset",
                "archive_revisions",
            }
            assert all(
                "warehouse" not in t["properties"] and "path" not in t["properties"]
                for t in tools.values()
            )
            for name, args, expected in [
                ("archive_verify", {"dataset_id": "population"}, "checked"),
                ("archive_history", {"dataset_id": "population"}, "digest"),
                (
                    "archive_dataset",
                    {"dataset_id": "population", "version": pins["population"]},
                    "10650000",
                ),
                (
                    "archive_revisions",
                    {
                        "dataset_id": "population",
                        "before": pins["population"],
                        "after": rev,
                    },
                    "removed",
                ),
                (
                    "annual_panel",
                    {"ids": IDS, "start": 2024, "end": 2025, "versions": pins},
                    "10650000",
                ),
            ]:
                response = await session.call_tool(name, args)
                assert not response.isError and expected in str(response.content)
            filtered = await session.call_tool(
                "archive_revisions",
                {
                    "dataset_id": "population",
                    "before": pins["population"],
                    "after": rev,
                    "value_change": "cleared",
                },
            )
            assert not filtered.isError
            assert filtered.structuredContent["total"] == 1
            assert filtered.structuredContent["rows"][0]["value_change"] == "cleared"
            response = await session.call_tool(
                "annual_panel", {"ids": IDS, "start": 2024, "end": 2025, "versions": {}}
            )
            assert response.isError

    asyncio.run(run())
    assert path.read_bytes() == original


def test_shared_periods_and_ambiguous_keys():
    from qazdatakit.warehouse import compare_records

    old = [{"date": "2024", "region": "Kazakhstan", "value": None}]
    new = [
        {"date": "2024", "region": "Kazakhstan", "value": 0},
        {"date": "2025", "region": "Kazakhstan", "value": None},
    ]
    options = {"dimension": "region", "limit": 100, "offset": 0, "overlap_only": True}
    result = compare_records(old, new, **options)
    assert result["shared_keys"] == 1
    assert result["counts"] == {"changed": 1, "added": 0, "removed": 0}
    with pytest.raises(DataError, match="Ambiguous"):
        compare_records(old * 2, new, **options)


def test_currency_revision(tmp_path):
    payload = fixture("nb")
    with Kazakhstan(
        warehouse=tmp_path / "fx.sqlite",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=payload)),
    ) as kz:
        key = "exchange_rates"
        before = kz.sync([key])[key]
        payload = payload.replace(b"320.50", b"320.500")
        after = kz.sync([key], max_age=0)[key]
        delta = kz.revisions(key, before, after)
        assert delta["total"] == 1
        change = delta["rows"][0]
        assert change["currency"] == "AUD"
        assert change["value_change"] == "unchanged"
        assert change["changed_fields"] == ["raw_value"]
        assert change["before"]["value"] == change["after"]["value"]
        assert change["after"]["raw_value"] == "320.500"


def test_wdi_capture_review(saved, tmp_path, monkeypatch):
    path, _, revised, _ = saved
    script = Path(__file__).resolve().parents[1] / "scripts" / "compare_wdi_snapshot.py"
    compare = runpy.run_path(str(script))["compare"]
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ".research"
    root.mkdir()
    (root / "wb").write_bytes(fixture("wb"))
    report = compare(path, "population", revised)
    assert report["snapshot"]["observed_range"] == [1960, 2025]
    assert report["archive"]["observed_range"] == [1959, 2025]
    assert report["shared_keys"] == 65 and report["total"] == 1
    assert report["rows"][0]["date"] == "2025"
    assert report["rows"][0]["after"]["value"] is None


def test_labour_replay_preserves_saved_lookup(monkeypatch):
    ids = ["labor.employed", "labor.employees"]
    pins = dict(zip(ids, (1, 2), strict=True))
    frames = {
        key: pd.DataFrame(
            {
                "date": ["2024", "2025", "2025"],
                "region": ["Almaty", "Almaty", "South Kazakhstan"],
                "geography_level": ["region"] * 3,
                "kato_current": ["saved", "saved", None],
                "value": [1, 2, None],
            }
        )
        for key in ids
    }

    def replay(key, version):
        assert version == pins[key]
        return frames[key]

    with Kazakhstan() as kz:
        monkeypatch.setattr(kz, "local", replay)
        panel = kz.panel(ids, 2025, 2025, regional=True, versions=pins)
        assert len(panel) == 2
        codes = panel.set_index("region").kato_current
        assert codes["Almaty"] == "saved" and pd.isna(codes["South Kazakhstan"])
        frames[ids[1]].loc[1, "kato_current"] = "different"
        with pytest.raises(DataError, match="KATO"):
            kz.panel(ids, 2025, 2025, regional=True, versions=pins)


def test_upgrade_isolates_invalid_versions(saved):
    path, pins, rev, meta = saved
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE versions SET metadata='{' WHERE version=?", (rev,))
        db.execute("UPDATE versions SET types='[]' WHERE version=?", (meta,))
        db.execute(
            "UPDATE versions SET dataset='population' WHERE version=?",
            (pins["inflation"],),
        )
    with Kazakhstan(warehouse=path) as kz:
        assert kz.upgrade() == {
            "verified_v1": 0,
            "upgraded": 0,
            "already_v2": 1,
            "rejected": 3,
        }
        assert kz.local("population", pins["population"]).attrs["digest_format"] == 2


def test_wdi_batch_review(saved, tmp_path, monkeypatch):
    path, _, _, latest = saved
    script = Path(__file__).resolve().parents[1] / "scripts" / "compare_wdi_snapshot.py"
    review = runpy.run_path(str(script))["review_all"]
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ".research"
    root.mkdir()
    (root / "wb").write_bytes(fixture("wb"))
    before = path.read_bytes()
    report = review(path)
    assert report["counts"]["compared"] == 1
    assert report["counts"]["unavailable"] == len(report["datasets"]) - 1
    item = report["datasets"]["population"]
    assert item["archive"]["version"] == latest
    assert item["coverage"] == "partial"
    assert item["type_changes"] == {}
    assert item["release_changed"] is True
    assert item["changed_periods"] == ["2025"]
    assert item["value_change_counts"]["cleared"] == 1
    assert report["value_change_counts"] == item["value_change_counts"]
    assert "rows" not in item
    assert report["datasets"]["inflation"]["status"] == "snapshot_unavailable"
    assert report["datasets"]["economy.gdp"]["status"] == "archive_unavailable"
    assert path.read_bytes() == before


def test_wdi_schema_difference(saved, tmp_path, monkeypatch):
    from qazdatakit.warehouse import Warehouse

    path, pins, _, _ = saved
    script = Path(__file__).resolve().parents[1] / "scripts" / "compare_wdi_snapshot.py"
    compare = runpy.run_path(str(script))["compare"]
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ".research"
    root.mkdir()
    (root / "wb").write_bytes(fixture("wb"))
    with Kazakhstan(warehouse=path) as kz:
        frame = kz.local("population", pins["population"])
        frame["value"] = frame.value.astype("float64")
        frame.attrs["retrieved_at"] = "2030-01-01"
        version = Warehouse(path).save(frame)
    result = compare(path, "population", version)
    assert result["coverage"] == "full"
    assert result["type_changes"]["value"] == {
        "snapshot": "Int64",
        "archive": "float64",
    }


def test_wdi_review_no_shared_keys(saved):
    path, pins, _, _ = saved
    script = Path(__file__).resolve().parents[1] / "scripts" / "compare_wdi_snapshot.py"
    compare = runpy.run_path(str(script))["_compare"]
    with Kazakhstan(warehouse=path) as kz:
        archived = kz.local("population", pins["population"])
    first = archived.iloc[:1].copy()
    first.attrs["snapshot_sha256"] = "synthetic"
    report = compare("population", first, archived.iloc[-1:])
    assert report["coverage"] == "none"
    assert report["archive_only"] == report["snapshot_only"] == 1
    assert report["total"] == report["shared_keys"] == 0


def test_value_change_classification():
    from qazdatakit.warehouse import compare_records

    pairs = [(None, 0), (1, None), (5, 4), (1, 1.0), (True, 1), ("bad", 2), (4, 6)]

    def rows(side):
        return [
            {"date": str(2000 + i), "region": "Kazakhstan", "value": pair[side]}
            for i, pair in enumerate(pairs)
        ]

    old, new = rows(0), rows(1)
    old.append({"date": "1998", "region": "Kazakhstan", "value": 1})
    new.append({"date": "1999", "region": "Kazakhstan", "value": 2})
    page = compare_records(old, new, dimension="region", limit=10, offset=0)
    assert page["counts"] == {"added": 1, "removed": 1, "changed": 7}
    assert page["value_change_counts"] == {
        "filled": 1,
        "cleared": 1,
        "revised": 2,
        "unchanged": 1,
        "unclassified": 2,
    }
    assert [row["value_change"] for row in page["rows"][:2]] == [None, None]
    filtered = compare_records(
        old, new, dimension="region", limit=1, offset=1, value_change="revised"
    )
    assert filtered["total"] == filtered["counts"]["changed"] == 2
    assert [row["date"] for row in filtered["rows"]] == ["2006"]


def test_filter_revisions(saved, monkeypatch, capsys):
    path, pins, revision, _ = saved
    before = pins["population"]
    with Kazakhstan(warehouse=path) as kz:
        report = kz.revisions("population", before, revision, value_change="cleared")
        assert report["total"] == 1
        assert report["rows"][0]["date"] == "2025"
        assert report["rows"][0]["value_change"] == "cleared"
        with pytest.raises(ValueError, match="value_change"):
            kz.revisions("population", before, revision, value_change="other")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "qazdata",
            "revisions",
            str(path),
            "population",
            str(before),
            str(revision),
            "--value-change",
            "cleared",
        ],
    )
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out) == report
