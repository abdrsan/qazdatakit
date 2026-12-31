"""Offline CLI coverage: catalog, validation, warehouse and Atlas commands."""

import json
import sys

import pandas as pd
import pytest

from qazdatakit import cli
from qazdatakit.warehouse import Warehouse


def _run(monkeypatch, capsys, argv):
    monkeypatch.setattr(sys, "argv", argv)
    code = cli.main()
    return code, capsys.readouterr()


def test_sources_and_search(monkeypatch, capsys):
    code, out = _run(monkeypatch, capsys, ["qazdata", "sources"])
    assert code == 0 and json.loads(out.out)
    code, out = _run(monkeypatch, capsys, ["qazdata", "search", "unemployment"])
    assert code == 0 and json.loads(out.out)


def test_info_and_validate(monkeypatch, capsys, tmp_path):
    code, out = _run(monkeypatch, capsys, ["qazdata", "info", "regional_population"])
    assert code == 0
    assert json.loads(out.out)["id"] == "regional_population"
    csv = tmp_path / "d.csv"
    csv.write_text("date,region,value\n2020,Kazakhstan,4.8\n")
    code, out = _run(monkeypatch, capsys, ["qazdata", "validate", str(csv)])
    assert code == 0
    assert json.loads(out.out)["rows"] == 1


@pytest.fixture
def archive(tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    for i, value in enumerate((4.8, 4.9)):
        df = pd.DataFrame(
            {"date": ["2019"], "region": ["Kazakhstan"], "value": [value]}
        )
        df.attrs.update(
            {
                "id": "labor.unemployment",
                "retrieved_at": f"2026-12-2{7 + i}",
                "requests": {},
                "source": "test",
                "indicator": "T1",
                "unit": "%",
                "url": "https://example.invalid/x",
                "source_updated": "2026-12-01",
            }
        )
        w.save(df)
    return w.path


def test_history_local_revisions_upgrade(monkeypatch, capsys, archive):
    for argv in (
        ["qazdata", "history", str(archive), "labor.unemployment"],
        ["qazdata", "local", str(archive), "labor.unemployment"],
        ["qazdata", "revisions", str(archive), "labor.unemployment", "1", "2"],
        ["qazdata", "upgrade", str(archive)],
    ):
        code, out = _run(monkeypatch, capsys, argv)
        assert code == 0, argv
        assert out.out.strip()


def test_local_strict_refuses_known_defect(monkeypatch, capsys, tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    df = pd.DataFrame(
        {
            "date": ["2019"],
            "region": ["Kazakhstan"],
            "value": [3.6],
        }
    )
    df.attrs.update(
        {
            "id": "labor.regional_unemployment",
            "retrieved_at": "2026-12-27",
            "requests": {},
        }
    )
    w.save(df)
    code, out = _run(
        monkeypatch,
        capsys,
        ["qazdata", "local", str(w.path), "labor.regional_unemployment"],
    )
    assert code == 0
    assert json.loads(out.out)["metadata"]["quality_flags"][0]["id"] == "KI-001"
    code, out = _run(
        monkeypatch,
        capsys,
        [
            "qazdata",
            "local",
            str(w.path),
            "labor.regional_unemployment",
            "--quality",
            "strict",
        ],
    )
    assert code == 2


def test_places_via_atlas(monkeypatch, capsys):
    class FakeAtlas:
        def search(self, *a, **kw):
            return {"rows": [], "total": 0}

    monkeypatch.setattr(cli, "Atlas", lambda: FakeAtlas())
    code, out = _run(monkeypatch, capsys, ["qazdata", "places", "Алматы"])
    assert code == 0
    assert json.loads(out.out)["total"] == 0


def test_upgrade_missing_archive(monkeypatch, capsys, tmp_path):
    path = tmp_path / "missing.sqlite"
    code, out = _run(monkeypatch, capsys, ["qazdata", "upgrade", str(path)])
    assert code == 2 and "does not exist" in json.loads(out.err)["error"]
    assert not path.exists()


def test_verify_archive_versions(archive, monkeypatch, capsys):
    import sqlite3
    from contextlib import closing

    args = ["qazdata", "verify", str(archive), "labor.unemployment"]
    original = archive.read_bytes()
    code, out = _run(monkeypatch, capsys, args)
    assert code == 0
    report = json.loads(out.out)
    assert report["checked"] == report["counts"]["v2"] == 2
    assert archive.read_bytes() == original
    with closing(sqlite3.connect(archive)) as db, db:
        db.execute("UPDATE versions SET metadata='[]' WHERE version=1")
    before = archive.read_bytes()
    code, out = _run(monkeypatch, capsys, args)
    assert code == 1
    report = json.loads(out.out)
    assert [item["status"] for item in report["versions"]] == ["rejected", "v2"]
    assert report["counts"]["rejected"] == 1
    assert archive.read_bytes() == before


def test_verify_missing_archive(tmp_path, monkeypatch, capsys):
    path = tmp_path / "missing.sqlite"
    code, out = _run(monkeypatch, capsys, ["qazdata", "verify", str(path)])
    assert code == 2 and "does not exist" in out.err
    assert not path.exists()


def test_verify_detects_missing_records_and_empty_selection(
    archive, monkeypatch, capsys
):
    import sqlite3
    from contextlib import closing

    args = ["qazdata", "verify", str(archive)]
    code, out = _run(monkeypatch, capsys, [*args, "population"])
    assert code == 2 and "No matching" in out.err
    with closing(sqlite3.connect(archive)) as db, db:
        db.execute("DELETE FROM observations WHERE version=2")
    code, out = _run(monkeypatch, capsys, args)
    assert code == 1
    report = json.loads(out.out)
    assert report["counts"] == {
        "v2": 1,
        "v1-legacy": 0,
        "v2-migrated": 0,
        "rejected": 1,
    }
    assert report["versions"][-1]["version"] == 2
    assert report["versions"][-1]["status"] == "rejected"


@pytest.mark.parametrize(
    "target",
    [
        "existing.json",
        "missing/report.json",
        "store.db",
        "store.db-wal",
        "STORE.DB-WAL",
        "result.json/",
        "store.db-shm",
        "store.db-journal",
        "",
    ],
)
def test_manifest_destination_checked_before_refresh(
    tmp_path, monkeypatch, capsys, target
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "existing.json").write_text("keep")
    monkeypatch.setattr(
        cli.Kazakhstan,
        "refresh",
        lambda *args, **kwargs: pytest.fail("unexpected refresh"),
    )
    code, streams = _run(
        monkeypatch,
        capsys,
        ["qazdata", "refresh", "store.db", "population", "--manifest", target],
    )
    assert code == 2 and json.loads(streams.err)["error"]
    assert (tmp_path / "existing.json").read_text() == "keep"
    assert not (tmp_path / "store.db").exists()


@pytest.mark.parametrize("failure", ["disk", "race", None])
def test_atomic_refresh_manifest(tmp_path, monkeypatch, capsys, failure):
    import os

    target = tmp_path / "result.json"
    report = {"population": {"action": "created", "title": "Население"}}

    def refresh(*args, **kwargs):
        if failure == "race":
            target.write_text("concurrent")
        return report

    def disk_full(fd):
        raise OSError("disk full")

    monkeypatch.setattr(cli.Kazakhstan, "refresh", refresh)
    if failure == "disk":
        monkeypatch.setattr(os, "fsync", disk_full)
    code, streams = _run(
        monkeypatch,
        capsys,
        [
            "qazdata",
            "refresh",
            str(tmp_path / "store.db"),
            "population",
            "--manifest",
            str(target),
        ],
    )
    assert code == (2 if failure else 0)
    assert json.loads(streams.out) == report
    if failure:
        assert "manifest" in json.loads(streams.err)["error"].lower()
    if failure == "race":
        assert target.read_text() == "concurrent"
    elif failure == "disk":
        assert not target.exists()
    else:
        assert json.loads(target.read_text(encoding="utf8")) == report
        if os.name == "posix":
            assert target.stat().st_mode & 0o077 == 0
    assert set(tmp_path.iterdir()) == ({target} if failure != "disk" else set())


def test_manifest_unsupported_filesystem(tmp_path, monkeypatch, capsys):
    import os

    def unsupported(*args):
        raise OSError("links unsupported")

    monkeypatch.setattr(os, "link", unsupported)
    monkeypatch.setattr(
        cli.Kazakhstan,
        "refresh",
        lambda *args, **kwargs: pytest.fail("unexpected refresh"),
    )
    code, streams = _run(
        monkeypatch,
        capsys,
        [
            "qazdata",
            "refresh",
            str(tmp_path / "store.db"),
            "population",
            "--manifest",
            str(tmp_path / "new.json"),
        ],
    )
    assert code == 2 and "links unsupported" in json.loads(streams.err)["error"]
    assert not list(tmp_path.iterdir())


def test_manifest_partial_batch_roundtrip(tmp_path, monkeypatch, capsys):
    import httpx
    from test_sdk import fixture

    def serve(req):
        if "SP.POP" in str(req.url):
            return httpx.Response(200, content=fixture("wb"))
        return httpx.Response(503)

    sdk = cli.Kazakhstan
    monkeypatch.setattr(
        cli,
        "Kazakhstan",
        lambda **kwargs: sdk(**kwargs, transport=httpx.MockTransport(serve), retries=0),
    )
    archive = tmp_path / "private" / "study.db"
    target = archive.with_suffix(".json")
    code, streams = _run(
        monkeypatch,
        capsys,
        [
            "qazdata",
            "refresh",
            str(archive),
            "population",
            "inflation",
            "--manifest",
            str(target),
        ],
    )
    data = json.loads(target.read_text(encoding="utf8"))
    assert code == 1 and data == json.loads(streams.out)
    assert data["inflation"]["action"] == "failed"
    with sdk(warehouse=archive) as client:
        assert data["population"]["checksum"] == client.status("population")["checksum"]
