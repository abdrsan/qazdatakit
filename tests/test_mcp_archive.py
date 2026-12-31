"""Opt-in MCP archive tools: host-side enablement, guards and responses."""

import asyncio

import pandas as pd
import pytest

from qazdatakit import mcp
from qazdatakit.warehouse import Warehouse


def _archive_file(tmp_path):
    w = Warehouse(tmp_path / "arch.sqlite")
    w.initialize()
    df = pd.DataFrame(
        {
            "date": ["2019", "2020"],
            "region": ["Kazakhstan", "Kazakhstan"],
            "value": [3.6, 4.8],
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
    return w.path


@pytest.fixture
def archive(tmp_path, monkeypatch):
    path = _archive_file(tmp_path)
    if "archive_history" not in mcp.server._tool_manager._tools:
        monkeypatch.setattr(mcp, "_archive", None)
        mcp.enable_archive(str(path))
    monkeypatch.setattr(mcp, "_archive", path)
    return path


def _call(name, args):
    return asyncio.run(mcp.server.call_tool(name, args))


def test_enable_archive_guards(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp, "_archive", None)
    with pytest.raises(ValueError):
        mcp.enable_archive(str(tmp_path / "missing.sqlite"))
    path = _archive_file(tmp_path)
    mcp.enable_archive(str(path))
    with pytest.raises(ValueError):
        mcp.enable_archive(str(path))  # already enabled


def test_archive_history(archive):
    _content, payload = _call(
        "archive_history", {"dataset_id": "labor.regional_unemployment"}
    )
    assert payload["result"][0]["version"] == 1
    assert payload["result"][0]["digest"]


def test_archive_dataset(archive):
    _content, payload = _call(
        "archive_dataset", {"dataset_id": "labor.regional_unemployment", "version": 1}
    )
    rows = payload["rows"]
    assert rows[0]["value"] == 3.6


def test_archive_tool_limit_validation(archive):
    from mcp.server.fastmcp.exceptions import ToolError

    with pytest.raises(ToolError):
        _call(
            "archive_history", {"dataset_id": "labor.regional_unemployment", "limit": 0}
        )


def test_archive_labour_report(archive, monkeypatch, capsys):
    import json
    import sys

    from mcp.server.fastmcp.exceptions import ToolError

    from qazdatakit import Kazakhstan, cli

    store = Warehouse(archive)
    pins = {"labor.regional_unemployment": 1}
    for key, value in [("labor.unemployed", 4), ("labor.regional_force", 100)]:
        frame = pd.DataFrame(
            {"date": ["2019"], "region": ["Kazakhstan"], "value": [value]}
        )
        frame.attrs.update(id=key, retrieved_at="2026-12-27", requests={})
        pins[key] = store.save(frame)
    before = archive.read_bytes()
    with Kazakhstan(warehouse=archive) as kz:
        expected = kz.check_consistency(versions=pins)
    monkeypatch.setattr(
        sys,
        "argv",
        ["qazdata", "labour-check", str(archive), "--versions", json.dumps(pins)],
    )
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out) == expected
    _, report = _call("archive_labour_check", {"versions": pins})
    assert report == expected
    assert report["versions"] == pins
    assert report["mode"] == "warehouse"
    assert report["skipped_details"][0]["date"] == "2020"
    with pytest.raises(ToolError):
        _call("archive_labour_check", {"versions": {}})
    assert archive.read_bytes() == before


def test_archive_verify(archive):
    from qazdatakit import Kazakhstan

    before = archive.read_bytes()
    with Kazakhstan(warehouse=archive) as kz:
        expected = kz.verify_archive()
    _, payload = _call("archive_verify", {})
    assert payload == expected
    assert payload["counts"]["v2"] == 1
    assert str(archive) not in str(payload)
    assert archive.read_bytes() == before
