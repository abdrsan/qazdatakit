import json

import httpx
import pytest
from test_sdk import fixture

from qazdatakit import DataError, Kazakhstan


def test_conditional_refresh_and_recovery(tmp_path):
    calls = []
    payload = json.loads(fixture("wb"))

    def serve(req):
        calls.append(req)
        n = len(calls)
        if n == 2:
            assert req.headers["if-none-match"] == '"one"'
            return httpx.Response(304)
        if n == 3:
            return httpx.Response(503)
        if n == 4:
            payload[1][0]["value"] += 10
        return httpx.Response(
            200, json=payload, headers={"etag": '"one"' if n == 1 else '"two"'}
        )

    path = tmp_path / "local.sqlite"

    def client():
        return Kazakhstan(
            warehouse=path, retries=0, transport=httpx.MockTransport(serve)
        )

    with client() as k:
        a = k.refresh(["population"])["population"]
        assert a["action"] == "created"
        assert k.refresh(["population"])["population"]["action"] == "cached"
    with client() as k:
        b = k.refresh(["population"], force=True)["population"]
        assert b["action"] == "not_modified"
        assert b["last_successful_fetch_at"] == a["last_successful_fetch_at"]
        assert b["last_checked_at"] > a["last_checked_at"]
        c = k.refresh(["population"], force=True)["population"]
        assert c["freshness_status"] == "SOURCE_UNAVAILABLE"
        assert len(k.history("population")) == 1
        assert k.status("population")["dataset_version"] == a["dataset_version"]
        d = k.refresh(["population"])["population"]
        assert (
            d["action"] == "updated"
            and d["changes"]["value_change_counts"]["revised"] == 1
        )
        assert (
            k.status("population", a["dataset_version"])["freshness_status"]
            == "UPDATE_AVAILABLE"
        )
        assert k.local("population", a["dataset_version"]).value.iloc[-1] == 10650000
    assert len(calls) == 4


def test_reject_bad_update(tmp_path):
    body = json.loads(fixture("wb"))
    with Kazakhstan(
        warehouse=tmp_path / "a.sqlite",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=body)),
    ) as k:
        v = k.sync(["population"])
        for row in body[1]:
            row["value"] = None
        with pytest.raises(DataError):
            k.sync(["population"], max_age=0)
        assert k.local("population").attrs["version"] == v["population"]
        assert k.status("population")["freshness_status"] == "UNKNOWN"
        assert "update_rejected" in k.status("population")["quality_warnings"]


def test_numeric_regression_and_last_modified(tmp_path):
    body = json.loads(fixture("wb"))
    stamp = "Thu, 17 Dec 2026 12:00:00 GMT"

    def serve(req):
        if body[1][0]["value"] is None:
            assert req.headers["if-modified-since"] == stamp
        return httpx.Response(200, json=body, headers={"Last-Modified": stamp})

    with Kazakhstan(
        warehouse=tmp_path / "a.sqlite", transport=httpx.MockTransport(serve)
    ) as k:
        a = k.refresh(["population"])["population"]
        body[1][0]["value"] = None
        b = k.refresh(["population"], force=True)["population"]
        assert b["action"] == "failed" and "regressed" in b["error"]
        assert b["checksum"] == a["checksum"]


def test_cite_and_interfaces(tmp_path, monkeypatch, capsys):
    import sys

    from qazdatakit import cli, mcp

    path = tmp_path / "cite.sqlite"
    monkeypatch.setattr(mcp, "_archive", None)
    with pytest.raises(ValueError, match="warehouse"):
        mcp.cite_dataset("population", version=1)
    assert "Catalog metadata only" in mcp.cite_dataset("population")
    assert (
        mcp.dataset_status("energy.biofuel_electricity")["freshness_status"]
        == "HISTORICAL"
    )
    with Kazakhstan(
        warehouse=path,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=fixture("wb"))
        ),
    ) as client:
        v = client.sync(["population"])["population"]
        m = client.status("population")
        for fmt in ("text", "apa", "bibtex", "json", "csl-json"):
            citation = client.cite("population", v, format=fmt)
            assert m["checksum"] in citation and "World Bank WDI" in citation
        assert json.loads(citation)["type"] == "dataset"
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "qazdata",
                "cite",
                "population",
                "--version",
                str(v),
                "--warehouse",
                str(path),
                "--format",
                "json",
            ],
        )
        assert cli.main() == 0
        assert json.loads(capsys.readouterr().out)["accessed"] == m["retrieved_at"][:10]


def test_public_catalog_retains_metadata_without_observations(tmp_path):
    import runpy
    from pathlib import Path

    build = runpy.run_path(str(Path(__file__).parents[1] / "scripts/build_catalog.py"))[
        "build"
    ]
    rows = build(tmp_path)
    assert len(rows) == 100
    assert all({"ru", "en"} <= set(m["names"]) and m["license"] for m in rows.values())
    assert sum(m["freshness_status"] == "HISTORICAL" for m in rows.values()) == 21
    key = "population"
    last = rows[key]["latest_observation_period"]
    failed = build(
        tmp_path,
        {
            key: {
                "action": "failed",
                "last_checked_at": "2026-12-31T00:00:00+00:00",
                "error": "PRIVATE_ERROR",
                "value": "PRIVATE_VALUE",
            }
        },
    )
    assert (
        failed[key]["latest_observation_period"] == last
        and failed[key]["freshness_status"] == "SOURCE_UNAVAILABLE"
    )
    rejected = build(
        tmp_path,
        {
            key: {
                "action": "failed",
                "freshness_status": "UNKNOWN",
                "last_checked_at": "2026-12-31T01:00:00+00:00",
            }
        },
    )
    assert rejected[key]["freshness_status"] == "UNKNOWN"
    assert rejected[key]["quality_warnings"].count("check_failed") == 1
    for name in ("index.html", "catalog.json"):
        assert "PRIVATE_" not in (tmp_path / name).read_text(encoding="utf8")


def test_new_period_and_replay(tmp_path):
    body = json.loads(fixture("wb"))
    with Kazakhstan(
        warehouse=tmp_path / "v.sqlite",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=body)),
    ) as client:
        first = client.refresh(["population"])["population"]
        body[1].insert(0, {**body[1][0], "date": "2026"})
        body[0]["total"] += 1
        second = client.refresh(["population"], force=True)["population"]
        assert second["action"] == "updated", second.get("error")
        assert second["changes"]["counts"]["added"] == 1
        assert (
            client.status("population", first["dataset_version"])["checksum"]
            == first["checksum"]
        )


def test_truncation_and_damage_are_isolated(tmp_path):
    import sqlite3
    from contextlib import closing

    path = tmp_path / "damage.sqlite"
    body = json.loads(fixture("wb"))

    def serve(req):
        if "SP.POP" in str(req.url):
            return httpx.Response(200, json=body)
        return httpx.Response(200, content=fixture("cpi"))

    with Kazakhstan(warehouse=path, transport=httpx.MockTransport(serve)) as client:
        client.refresh(["population"])
        body[1].pop()
        body[0]["total"] -= 1
        assert (
            client.refresh(["population"], force=True)["population"]["action"]
            == "failed"
        )
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE versions SET digest='damaged'")
        batch = client.refresh(["population", "inflation"])
        assert "archive_unreadable" in batch["population"]["quality_warnings"]
        assert batch["inflation"]["action"] == "created"


def test_catalog_drift_preserves_capture_and_refuses_cache(tmp_path, monkeypatch):
    from qazdatakit.catalog import CATALOG

    original = CATALOG["population"]
    with Kazakhstan(
        warehouse=tmp_path / "drift.sqlite",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=fixture("wb"))
        ),
    ) as k:
        first = k.refresh(["population"])["population"]
        monkeypatch.setitem(
            CATALOG,
            "population",
            original.model_copy(
                update={
                    "geography": "changed",
                    "note": "new note",
                    "terms": None,
                    "url": original.url + "-changed",
                }
            ),
        )
        status = k.status("population")
        assert status["freshness_status"] == "UNKNOWN"
        assert "catalog_definition_changed" in status["quality_warnings"]
        citation = json.loads(k.cite("population", format="json"))
        for field in ("source_url", "geography", "limitations", "license", "checksum"):
            assert citation[field] == first[field]
        assert k.refresh(["population"])["population"]["action"] == "failed"


@pytest.mark.parametrize("existing", [True, False])
def test_concurrent_refresh_cannot_replace_newer_revision(tmp_path, existing):
    path = tmp_path / "race.sqlite"
    body = json.loads(fixture("wb"))

    def winner(req):
        return httpx.Response(200, json=body)

    def delayed(req):
        stale = httpx.Response(200, json=body)
        body[1][0]["value"] += 1
        with Kazakhstan(warehouse=path, transport=httpx.MockTransport(winner)) as other:
            other.sync(["population"], max_age=0)
        return stale

    if existing:
        with Kazakhstan(
            warehouse=path, transport=httpx.MockTransport(winner)
        ) as initial:
            initial.sync(["population"])
    with Kazakhstan(warehouse=path, transport=httpx.MockTransport(delayed)) as client:
        report = client.refresh(["population"], force=True)["population"]
        assert report["action"] == "failed" and "Archive changed" in report["error"]
        assert client.local("population").value.iloc[-1] == body[1][0]["value"]
        assert len(client.history("population")) == 1 + int(existing)


def test_metadata_change_requires_full_recheck(tmp_path, monkeypatch):
    from qazdatakit.catalog import CATALOG

    calls = []

    def serve(req):
        calls.append(req)
        assert "if-none-match" not in req.headers
        return httpx.Response(200, content=fixture("wb"), headers={"ETag": '"same"'})

    with Kazakhstan(
        warehouse=tmp_path / "metadata.sqlite", transport=httpx.MockTransport(serve)
    ) as k:
        original = CATALOG["population"]
        first = k.refresh(["population"])["population"]
        monkeypatch.setitem(
            CATALOG,
            "population",
            original.model_copy(update={"note": "Updated limitations"}),
        )
        assert k.status("population")["freshness_status"] == "UNKNOWN"
        result = k.refresh(["population"])["population"]
        assert len(calls) == 2 and result["action"] == "updated"
        assert result["limitations"] == "Updated limitations"
        assert (
            k.status("population", first["dataset_version"])["limitations"]
            == original.note
        )


@pytest.fixture
def site_builder():
    import runpy
    from pathlib import Path

    return runpy.run_path(str(Path(__file__).parents[1] / "scripts/build_catalog.py"))[
        "build"
    ]


@pytest.mark.parametrize(
    "field,value",
    [
        ("geography", "other"),
        ("source", "other"),
        ("expected_update_frequency", "monthly"),
        ("last_checked_at", "2999-01-01T00:00:00+00:00"),
        ("last_checked_at", "2000-01-01T00:00:00+00:00"),
        ("last_checked_at", "2026-12-31T12:00:00"),
        ("last_checked_at", "bad"),
        ("last_checked_at", None),
    ],
)
def test_site_rejects_unverified_current(tmp_path, site_builder, field, value):
    from datetime import UTC, datetime

    rows = site_builder(tmp_path)
    rows["population"].update(
        freshness_status="CURRENT", last_checked_at=datetime.now(UTC).isoformat()
    )
    rows["population"][field] = value
    (tmp_path / "catalog.json").write_text(json.dumps(rows), encoding="utf8")
    assert site_builder(tmp_path)["population"]["freshness_status"] == "UNKNOWN"


@pytest.mark.parametrize(
    "field,value,warning",
    [
        ("first_observation_period", "2000", "history_truncated"),
        ("source_updated_at", "2000-01-01", "publication_regression"),
        ("latest_observation_period", "2000", "period_regression"),
    ],
)
def test_site_rejects_regression_and_recovers(
    tmp_path, site_builder, field, value, warning
):
    from datetime import UTC, datetime

    key = "population"
    old = site_builder(tmp_path)[key]
    fresh = {
        **old,
        "action": "created",
        "last_checked_at": datetime.now(UTC).isoformat(),
        "freshness_status": "CURRENT",
    }
    bad = site_builder(tmp_path, {key: {**fresh, field: value}})[key]
    assert bad["freshness_status"] == "UNKNOWN" and warning in bad["quality_warnings"]
    assert bad[field] == old[field]
    recovered = site_builder(tmp_path, {key: fresh})[key]
    assert (
        recovered["freshness_status"] == "CURRENT"
        and warning not in recovered["quality_warnings"]
    )


def test_site_allows_rolling_quotes(tmp_path, site_builder):
    from datetime import date, timedelta

    key = "exchange_rates"
    old = site_builder(tmp_path)[key]
    next_day = (
        date.fromisoformat(old["latest_observation_period"]) + timedelta(days=1)
    ).isoformat()
    new = {
        **old,
        "action": "created",
        "first_observation_period": next_day,
        "latest_observation_period": next_day,
    }
    assert (
        site_builder(tmp_path, {key: new})[key]["first_observation_period"] == next_day
    )


def test_manifest_distinguishes_old_group_from_current_series():
    from datetime import date

    import pandas as pd

    from qazdatakit.living import manifest

    d = Kazakhstan.describe("labor.employed")
    frame = pd.DataFrame(
        {
            "date": ["2009", str(date.today().year - 1)],
            "region": ["South Kazakhstan", "Astana"],
            "value": [1.0, 2.0],
        }
    )
    frame.attrs.update(d.model_dump())
    report = manifest(d, frame)
    assert report["freshness_status"] == "STALE"
    assert report["latest_period_stale"] is False
    assert report["stale_groups"] == {"South Kazakhstan": "2009"}
    frame.attrs["historical_selection"] = True
    assert manifest(d, frame)["stale_groups"] == {}
    assert manifest(d)["latest_period_stale"] is None
