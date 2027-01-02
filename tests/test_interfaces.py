import asyncio
import json
import os
import subprocess
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_sdk import client

from qazdatakit import cli, mcp


def test_cli(monkeypatch, capsys):
    monkeypatch.setattr(cli, "Kazakhstan", lambda: client("wb"))
    monkeypatch.setattr(
        sys, "argv", ["qazdata", "fetch", "population", "--start", "2025"]
    )
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["total"] == 1
    monkeypatch.setattr(sys, "argv", ["qazdata", "info", "invalid"])
    assert cli.main() == 2
    assert "error" in json.loads(capsys.readouterr().err)


def test_cli_redirected_windows_encoding(qazdata_command):
    command = [qazdata_command, "search", "population"]

    def output(encoding):
        return subprocess.run(
            command,
            env={**os.environ, "PYTHONIOENCODING": encoding},
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout

    utf8 = output("utf-8")
    legacy = output("cp1252")
    assert "Население" in utf8.decode("utf-8")
    assert json.loads(legacy.decode("ascii")) == json.loads(utf8)


def test_tool(monkeypatch):
    monkeypatch.setattr(mcp, "Kazakhstan", lambda **kw: client("past"))
    data = mcp.get_exchange_rates("2024-01-15", "UZS")
    assert data["quality"]["ok"] and data["metadata"]["retrieved_at"]
    assert data["rows"][0]["nominal"] == 100


def test_stdio(qazdata_command):
    async def run():
        params = StdioServerParameters(
            command=qazdata_command,
            args=["mcp"],
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert len(tools) == 20 and {
                "dataset_status",
                "cite_dataset",
                "economy_report",
                "analyze_series",
                "rank_regions",
            } <= {t.name for t in tools}
            response = await session.call_tool(
                "search_datasets", {"query": "inflation"}
            )
            assert not response.isError and "FP.CPI.TOTL.ZG" in str(response.content)

    asyncio.run(run())


def test_export_preserves_existing_file(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "population.csv"
    path.write_bytes(b"original")
    monkeypatch.setattr(cli, "Kazakhstan", lambda: client("wb"))
    monkeypatch.setattr(
        sys, "argv", ["qazdata", "export", "population", "--format", "csv"]
    )
    assert cli.main() == 2
    assert "population.csv" in json.loads(capsys.readouterr().err)["error"]
    assert path.read_bytes() == b"original"


def test_quality_before_pagination(monkeypatch, capsys):
    monkeypatch.setattr(cli, "Kazakhstan", lambda: client("wb"))
    monkeypatch.setattr(mcp, "Kazakhstan", lambda **kw: client("wb"))
    monkeypatch.setattr(sys, "argv", ["qazdata", "fetch", "population", "--limit", "1"])
    assert cli.main() == 0
    quality = json.loads(capsys.readouterr().out)["quality"]
    assert quality == mcp.get_dataset("population", limit=1)["quality"]
    assert quality["latest_value_period"] == "2025"


def test_mcp_response_byte_limit(monkeypatch):
    monkeypatch.setattr(mcp, "Kazakhstan", lambda **kw: client("wb"))
    monkeypatch.setattr(mcp, "result", lambda *args: {"rows": ["Қ" * 600_000]})
    with pytest.raises(ValueError, match="response exceeds 1 MB"):
        mcp.get_dataset("population")
    monkeypatch.setattr(mcp, "result", lambda *args: {"rows": ["Қ" * 100]})
    assert len(mcp.get_dataset("population")["rows"][0]) == 100


def test_mcp_validation_limits_only_returned_report(monkeypatch):
    with client("wb") as kz:
        frame = kz.get("population")
    monkeypatch.setattr(mcp.Kazakhstan, "get", lambda self, *args, **kwargs: frame)
    expected = mcp.get_dataset("population")
    del expected["rows"]
    frame["raw_region"] = "Қ" * 10_000
    with pytest.raises(ValueError, match="response exceeds 1 MB"):
        mcp.get_dataset("population")
    assert mcp.validate_dataset("population") == expected
    frame.attrs["note"] = "Қ" * 600_000
    with pytest.raises(ValueError, match="response exceeds 1 MB"):
        mcp.validate_dataset("population")


@pytest.mark.parametrize(
    "args", [{"limit": True}, {"offset": False}, {"limit": "1"}, {"offset": 1.0}]
)
def test_strict_mcp_pagination(args):
    from mcp.server.fastmcp.exceptions import ToolError

    with pytest.raises(ToolError, match="valid integer"):
        asyncio.run(
            mcp.server.call_tool("search_datasets", {"query": "population", **args})
        )
