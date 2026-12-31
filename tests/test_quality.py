"""Regression tests for the data-quality layer and warehouse digest v2."""

import json
import sqlite3
from contextlib import closing

import pandas as pd
import pytest

from qazdatakit import DataError, quality
from qazdatakit.warehouse import Warehouse


def _labour_frames():
    """Five defect rows mirroring the real BNS archive deltas."""
    rows = [
        ("2019", "Kazakhstan", 3.6, 440.652, 9221.481),
        ("2023", "East Kazakhstan", 3.4, 10.5, 225.8),
        ("2018", "Pavlodar", 4.4, 30.0, 631.6),
        ("2022", "Zhambyl", 4.8, 25.0, 503.9),
        ("2016", "North Kazakhstan", 5.1, 20.0, 402.9),
        ("2019", "Astana", 4.0, 20.0, 500.0),  # consistent row
    ]
    rate = pd.DataFrame(
        [(d, r, p) for d, r, p, _, _ in rows],
        columns=["date", "region", "value"],
    )
    rate.attrs["id"] = "labor.regional_unemployment"
    un = pd.DataFrame(
        [(d, r, u) for d, r, _, u, _ in rows],
        columns=["date", "region", "value"],
    )
    fo = pd.DataFrame(
        [(d, r, f) for d, r, _, _, f in rows],
        columns=["date", "region", "value"],
    )
    return rate, un, fo


def test_labour_consistency_flags_five_rows():
    rate, un, fo = _labour_frames()
    bad = quality.labour_consistency(un, fo, rate, tolerance_pp=0.1)
    got = {(b["date"], b["region"]) for b in bad}
    assert ("2019", "Kazakhstan") in got
    assert ("2019", "Astana") not in got
    kz = next(b for b in bad if b["region"] == "Kazakhstan")
    assert kz["delta_pp"] == pytest.approx(1.1785, abs=0.001)


def test_apply_flags_modes():
    rate, _, _ = _labour_frames()
    df = quality.apply_flags(rate.copy(), "warn")
    ids = [x["id"] for x in df.attrs.get("quality_flags", [])]
    assert ids == ["KI-001", "KI-002", "KI-003", "KI-004", "KI-005"]
    with pytest.raises(DataError):
        quality.apply_flags(rate.copy(), "strict")
    df2 = quality.apply_flags(rate.copy(), "raw")
    assert "quality_flags" not in df2.attrs


def _frame():
    df = pd.DataFrame(
        {
            "date": ["2019", "2020"],
            "region": ["Kazakhstan", "Kazakhstan"],
            "value": pd.Series([3.6, 4.8], dtype="Float64"),
        }
    )
    df.attrs.update(
        {
            "id": "test.series",
            "retrieved_at": "2026-12-27",
            "requests": {"u": "2026-01-01"},
        }
    )
    return df


def test_digest_v2_detects_type_mutation(tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    frame = _frame()
    w.save(frame)
    con = sqlite3.connect(w.path)
    con.execute(
        "UPDATE versions SET types=?",
        ('{"date":"object","region":"string","value":"boolean"}',),
    )
    con.commit()
    con.close()
    with pytest.raises(DataError):
        w.read("test.series", None)


def test_digest_v2_detects_value_mutation(tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    w.save(_frame())
    con = sqlite3.connect(w.path)
    con.execute(
        "UPDATE observations SET record=? WHERE position=0",
        ('{"date":"2019","region":"Kazakhstan","value":9.9}',),
    )
    con.commit()
    con.close()
    with pytest.raises(DataError):
        w.read("test.series", None)


def test_digest_deterministic(tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    a = w.save(_frame())
    df = w.read("test.series", a)
    assert df.attrs["digest_format"] == 2
    assert "integrity" not in df.attrs  # no legacy marker on v2 rows
    assert df.value.tolist() == [3.6, 4.8]


def test_legacy_v1_marked_and_upgrade(tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    w.save(_frame())
    # rewrite stored digest under v1 (values+meta only) to simulate legacy archive
    from qazdatakit.warehouse import _digest_v1

    with closing(sqlite3.connect(w.path)) as con, con:
        metadata = con.execute("SELECT metadata FROM versions").fetchone()[0]
        encoded = [
            r[0]
            for r in con.execute("SELECT record FROM observations ORDER BY position")
        ]
        v1 = _digest_v1(json.loads(metadata), encoded)
        con.execute("UPDATE versions SET digest=?", (v1,))
    df = w.read("test.series", None)
    assert df.attrs["digest_format"] == "v1-legacy"
    assert "legacy digest format v1" in df.attrs["integrity"]
    assert w.verify()["counts"]["v1-legacy"] == 1
    res = w.upgrade("test.series")
    assert res["upgraded"] == 1
    df2 = w.read("test.series", None)
    # Migrated rows must not claim full v2 trust: the original v1 digest
    # never covered the type map.
    assert w.verify()["counts"]["v2-migrated"] == 1
    assert df2.attrs["digest_format"] == "v2-migrated"
    assert "did not cover column types" in df2.attrs["integrity"]


def test_metadata_tamper_detected(tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    w.save(_frame())
    import json as _j

    con = sqlite3.connect(w.path)
    meta = _j.loads(con.execute("SELECT metadata FROM versions").fetchone()[0])
    meta["filters"] = {"region": "Forged"}
    con.execute("UPDATE versions SET metadata=?", (_j.dumps(meta),))
    con.commit()
    con.close()
    with pytest.raises(DataError):
        w.read("test.series", None)


def test_corrupted_archive_rejected(tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    w.save(_frame())
    # Truncate the file mid-content.
    data = w.path.read_bytes()
    w.path.write_bytes(data[: len(data) // 2])
    with pytest.raises((sqlite3.DatabaseError, DataError)):
        w.read("test.series", None)


def test_forged_legacy_row_rejected(tmp_path):
    """A v1-styled digest over tampered content must not verify anywhere."""
    import json as _j

    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    w.save(_frame())
    con = sqlite3.connect(w.path)
    con.execute(
        "UPDATE observations SET record=? WHERE position=0",
        ('{"date":"2019","region":"Kazakhstan","value":9.9}',),
    )
    meta = _j.loads(con.execute("SELECT metadata FROM versions").fetchone()[0])
    encoded = [
        r[0] for r in con.execute("SELECT record FROM observations ORDER BY position")
    ]
    from qazdatakit.warehouse import _digest_v1, _stable

    # Attacker recomputes the weaker legacy digest over the tampered rows.
    forged = _digest_v1(_stable(meta), encoded)
    con.execute("UPDATE versions SET digest=?", (forged,))
    con.commit()
    con.close()
    # It still verifies as v1 (types were never covered) — so _load must
    # surface the legacy marker rather than claiming integrity.
    df = w.read("test.series", None)
    assert df.attrs["digest_format"] == "v1-legacy"
    # And upgrade must not grant it full v2 trust.
    res = w.upgrade("test.series")
    assert res["upgraded"] == 1
    df2 = w.read("test.series", None)
    assert df2.attrs["digest_format"] == "v2-migrated"
    assert "re-fetch" in df2.attrs["integrity"]


def test_client_check_consistency_over_warehouse(tmp_path):
    from qazdatakit import Kazakhstan

    w = Warehouse(tmp_path / "w.sqlite")
    w.initialize()
    rate, un, fo = _labour_frames()
    for did, frame in (
        ("labor.regional_unemployment", rate),
        ("labor.unemployed", un),
        ("labor.regional_force", fo),
    ):
        f = frame.copy()
        f.attrs.update({"id": did, "retrieved_at": "2026-12-27", "requests": {}})
        w.save(f)
    kz = Kazakhstan(warehouse=w.path)
    out = kz.check_consistency()
    assert out["compared"] == 6 and out["skipped"] == 0
    assert out["rule"].startswith("labor.regional_unemployment")
    # Default 0.15 pp tolerance drops the smallest (0.134 pp) known delta.
    assert len(out["mismatches"]) == 4
    assert len(kz.check_consistency(tolerance_pp=0.1)["mismatches"]) == 5
    pinned = kz.check_consistency(
        tolerance_pp=0.1,
        versions={
            "labor.regional_unemployment": 1,
            "labor.unemployed": 2,
            "labor.regional_force": 3,
        },
    )
    assert len(pinned["mismatches"]) == 5
    with pytest.raises(ValueError):
        kz.check_consistency(tolerance_pp=-1)


def test_export_writes_meta_sidecar(tmp_path):
    from qazdatakit.output import export

    rate, _, _ = _labour_frames()
    df = quality.apply_flags(rate.copy(), "warn")
    df.attrs["requests"] = {"u": "2026-12-27"}
    out = tmp_path / "sel.csv"
    export(df, out)
    meta = tmp_path / "sel.csv.meta.json"
    assert meta.is_file()
    saved = __import__("json").loads(meta.read_text(encoding="utf-8"))
    assert [x["id"] for x in saved["quality_flags"]] == [
        "KI-001",
        "KI-002",
        "KI-003",
        "KI-004",
        "KI-005",
    ]
    assert saved["requests"] == {"u": "2026-12-27"}


def test_partial_labour_coverage():
    rate, un, fo = _labour_frames()
    un = un.iloc[1:].copy()
    fo.loc[1, "value"] = 0
    rate.loc[2, "value"] = float("inf")
    rate.loc[3, "value"] = None
    report = quality.labour_report(un, fo, rate)
    assert report["compared"] == 2
    assert report["skipped"] == 4
    assert report["mismatches"] == []
    fo["value"] = 0
    report = quality.labour_report(un, fo, rate)
    assert report["compared"] == 0 and report["skipped"] == 6


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1])
def test_bad_tolerance_before_io(bad):
    from qazdatakit import Kazakhstan

    with Kazakhstan() as kz, pytest.raises(ValueError, match="tolerance"):
        kz.check_consistency(tolerance_pp=bad)


def test_duplicate_labour_keys():
    rate, un, fo = _labour_frames()
    with pytest.raises(DataError, match="labour"):
        quality.labour_consistency(pd.concat([un, un]), fo, rate)


@pytest.mark.parametrize("published, count", [(4.15, 0), (4.1501, 1)])
def test_labour_tolerance_boundary(published, count):
    rate, un, fo = (frame.tail(1).copy() for frame in _labour_frames())
    rate["value"] = published
    assert len(quality.labour_consistency(un, fo, rate)) == count


@pytest.mark.parametrize("mode", ["strict", "warn", "raw"])
def test_consistency_modes(tmp_path, monkeypatch, mode):
    from qazdatakit import Kazakhstan

    rate, un, fo = _labour_frames()
    frames = dict(
        zip(
            ("labor.regional_unemployment", "labor.unemployed", "labor.regional_force"),
            (rate, un, fo),
            strict=True,
        )
    )
    w = Warehouse(tmp_path / "consistency.sqlite")
    w.initialize()
    pins = {}
    for key, f in frames.items():
        f.attrs.update(id=key, retrieved_at="2026-12-27", requests={})
        pins[key] = w.save(f)

    def fetch(self, key):
        return quality.apply_flags(frames[key].copy(), self.quality)

    monkeypatch.setattr(Kazakhstan, "get", fetch)
    with (
        Kazakhstan(quality=mode) as live,
        Kazakhstan(warehouse=w.path, quality=mode) as archive,
    ):
        expected = archive.check_consistency()
        assert expected == archive.check_consistency(versions=pins)
        remote = live.check_consistency()
        assert remote["mode"] == "remote" and remote["versions"] is None
        assert expected["versions"] == pins
        assert set(remote["inputs"]) == set(pins)
        assert all("digest" not in item for item in remote["inputs"].values())
        for field in ("mode", "versions", "inputs"):
            del remote[field], expected[field]
        assert remote == expected
        assert live.quality == mode


def test_labour_skip_details():
    rate, un, fo = _labour_frames()
    un = un.iloc[1:].copy()
    fo.loc[0, "value"] = 0
    rate.loc[1, "value"] = None
    rate.loc[2, "value"] = float("inf")
    un["value"] = un.value.astype(object)
    un.loc[3, "value"] = "bad"
    un.loc[4, "value"] = True
    report = quality.labour_report(un, fo, rate)
    assert report["compared"] == 1
    assert report["skipped"] == len(report["skipped_details"]) == 5
    reasons = {row["region"]: row["reasons"] for row in report["skipped_details"]}
    assert reasons["Kazakhstan"] == {
        "labor.unemployed": "missing_row",
        "labor.regional_force": "non_positive",
    }
    assert reasons["East Kazakhstan"] == {
        "labor.regional_unemployment": "missing_value"
    }
    assert reasons["Pavlodar"] == {"labor.regional_unemployment": "non_finite"}
    for region in ("Zhambyl", "North Kazakhstan"):
        assert reasons[region] == {"labor.unemployed": "invalid_number"}
    json.dumps(report, allow_nan=False)


def test_labour_report_replays_after_revision(tmp_path):
    from qazdatakit import Kazakhstan

    store = Warehouse(tmp_path / "labour.sqlite")
    store.initialize()
    keys = ("labor.regional_unemployment", "labor.unemployed", "labor.regional_force")
    frames = dict(zip(keys, _labour_frames(), strict=True))
    pins = {}
    for key, frame in frames.items():
        frame.attrs.update(
            id=key, retrieved_at="2026-12-27", source_updated=None, requests={}
        )
        pins[key] = store.save(frame)
    with Kazakhstan(warehouse=store.path) as kz:
        original = kz.check_consistency(tolerance_pp=0.1)
        assert original["versions"] == pins
        assert original["mode"] == "warehouse"
        for key in keys:
            source = original["inputs"][key]
            assert source["digest"] == store.history(key)[0]["digest"]
            assert source["retrieved_at"] == "2026-12-27"
            assert source["source_updated"] is None
        revised = frames[keys[0]].copy()
        revised.attrs["retrieved_at"] = "2026-12-28"
        revised.loc[0, "value"] = 4.8
        new_version = store.save(revised)
        latest = kz.check_consistency(tolerance_pp=0.1)
        assert latest["versions"][keys[0]] == new_version
        assert len(latest["mismatches"]) == len(original["mismatches"]) - 1
        saved = json.loads(json.dumps(original))
        assert (
            kz.check_consistency(
                versions=saved["versions"], tolerance_pp=saved["tolerance_pp"]
            )
            == original
        )
        assert str(store.path) not in json.dumps(original)


@pytest.mark.parametrize(
    "column,dtype",
    [
        ("value", "int64"),
        ("value", "bool"),
        ("value", "float32"),
        ("value", "not-a-dtype"),
        ("date", "int64"),
        ("region", None),
    ],
)
def test_legacy_types_cannot_change_observations(tmp_path, column, dtype):
    from qazdatakit.warehouse import _digest_v1

    w = Warehouse(tmp_path / "test.sqlite")
    w.initialize()
    frame = _frame()
    w.save(frame)
    with closing(sqlite3.connect(w.path)) as db, db:
        meta, types = db.execute("SELECT metadata,types FROM versions").fetchone()
        encoded = [
            r[0]
            for r in db.execute("SELECT record FROM observations ORDER BY position")
        ]
        mapping = json.loads(types)
        if dtype is None:
            del mapping[column]
        else:
            mapping[column] = dtype
        digest = _digest_v1(json.loads(meta), encoded)
        db.execute(
            "UPDATE versions SET digest=?,types=?", (digest, json.dumps(mapping))
        )
    original = w.path.read_bytes()
    report = w.verify()
    assert report["counts"]["rejected"] == 1
    assert report["versions"][0]["reason"] == "incompatible_types"
    with pytest.raises(DataError, match="type"):
        w.read("test.series", None)
    assert w.upgrade()["rejected"] == 1
    assert original == w.path.read_bytes()
