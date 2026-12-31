"""Regression tests for release archive checks."""

import runpy
from pathlib import Path

import pytest

checks = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "check_dist.py"))


def test_archive_links():
    names = {"pkg/docs/api.md", "pkg/README.md"}
    text = "[guide](../README.md#start) [same](#test) [web](https://example.org)"
    assert checks["check_links"]("pkg/docs/api.md", text, names) == 1
    with pytest.raises(ValueError, match="missing file"):
        checks["check_links"]("pkg/docs/api.md", "[missing](../BACKLOG.md)", names)


@pytest.mark.parametrize(
    "name",
    [
        "pkg/local/report.html",
        "pkg/.env",
        "pkg/data.sqlite",
        "pkg/docs/audit/private.md",
        "pkg/Reports/run.md",
        "pkg/tests/fixtures/wb",
        r"pkg\local\secret",
        "C:/private.txt",
    ],
)
def test_unexpected_distribution_files(name):
    with pytest.raises(ValueError, match="Unexpected archive path"):
        checks["check_paths"]({name})


def test_wheel_source_drift(tmp_path):
    from zipfile import ZipFile

    package = tmp_path / "qazdatakit"
    package.mkdir()
    module = package / "client.py"
    module.write_bytes(b"original")
    with ZipFile(tmp_path / "sample.whl", "w") as wheel:
        wheel.writestr("qazdatakit/client.py", b"original")
        checks["check_wheel_sources"](wheel, tmp_path)
        module.write_bytes(b"new revision")
        with pytest.raises(ValueError, match="Stale wheel"):
            checks["check_wheel_sources"](wheel, tmp_path)
        (package / "known_issues.json").write_bytes(b"{}")
        with pytest.raises(ValueError, match="source list"):
            checks["check_wheel_sources"](wheel, tmp_path)
