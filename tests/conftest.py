import sys
from pathlib import Path

import pytest


@pytest.fixture
def qazdata_command():
    """Use the entry point installed alongside the current test interpreter."""
    name = "qazdata.exe" if sys.platform == "win32" else "qazdata"
    command = Path(sys.executable).with_name(name)
    assert command.is_file(), f"Missing CLI entry point at {command}"
    return str(command)


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="Allow live requests")


def pytest_collection_modifyitems(config, items):
    if not config.getoption("--live"):
        for item in items:
            if "live" in item.keywords:
                item.add_marker(pytest.mark.skip(reason="requires --live"))
