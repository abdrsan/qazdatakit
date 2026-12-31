"""Exercise the first two README examples with no publisher access."""

import runpy
from pathlib import Path

import httpx
from test_sdk import client

import qazdatakit


def test_readme_quickstart(monkeypatch, capsys, tmp_path):
    def offline(*args, **kwargs):
        raise AssertionError("Unexpected network request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", offline)
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    examples = [part.split("```")[0] for part in readme.split("```python\n")[1:3]]
    script = tmp_path / "quickstart.py"
    script.write_text(examples[0], encoding="utf-8")
    runpy.run_path(str(script))
    assert "population" in capsys.readouterr().out
    monkeypatch.setattr(qazdatakit, "Kazakhstan", lambda: client("past"))
    script.write_text(examples[1], encoding="utf-8")
    runpy.run_path(str(script))
    # Synthetic fixture quotes 4.10 per 100 UZS.
    assert "0.041" in capsys.readouterr().out
