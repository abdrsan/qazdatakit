import json
import sys

import pandas as pd
import pytest
from openpyxl import load_workbook

from qazdatakit import Kazakhstan, cli, mcp
from qazdatakit.analytics import ECONOMY


def series(dates, values, frequency="annual"):
    frame = pd.DataFrame({"date": dates, "value": values})
    frame.attrs.update(frequency=frequency, unit="people")
    return frame


def test_calendar():
    data = series(["2023", "2021", "2022", "2025"], [121, 100, 110, 0])
    data.index = [4, 4, 2, 1]
    assert Kazakhstan.calculate(data, "yoy").yoy.iloc[0] == pytest.approx(10)
    assert Kazakhstan.calculate(data, "change").change.iloc[0] == 11
    assert Kazakhstan.calculate(data, "cagr").cagr.iloc[0] == pytest.approx(10)
    assert Kazakhstan.calculate(data, "index", base="2021")["index"].iloc[0] == 121
    assert (
        Kazakhstan.calculate(data, "moving_average", periods=2).moving_average.iloc[0]
        == 115.5
    )
    assert pd.isna(Kazakhstan.calculate(data, "change").change.iloc[-1])
    assert set(data) == {"date", "value"}
    with pytest.raises(ValueError):
        Kazakhstan.calculate(data, "pp")
    data.attrs["unit"] = "annual %"
    assert Kazakhstan.calculate(data, "pp").pp.iloc[0] == 11


def test_months_and_groups():
    df = series(
        ["2024-12", "2025-01", "2025-02", "2025-12", "2025-01", "2025-02"],
        [100, 0, 22, 121, 10, 15],
        "monthly",
    )
    df["region"] = ["A"] * 4 + ["B"] * 2
    mom = Kazakhstan.calculate(df, "mom").mom
    assert mom.iloc[1] == -100 and mom.iloc[5] == 50
    assert mom.isna().tolist() == [True, False, True, True, True, False]
    assert Kazakhstan.calculate(df, "yoy").yoy.iloc[3] == pytest.approx(21)
    assert pd.isna(
        Kazakhstan.calculate(df, "moving_average", periods=2).moving_average.iloc[3]
    )


@pytest.mark.parametrize(
    "metric,dates",
    [
        ("mom", ["2024"]),
        ("yoy", ["2024", "2024"]),
        ("index", ["2024"]),
        ("change", ["2024-13"]),
    ],
)
def test_reject(metric, dates):
    with pytest.raises(ValueError):
        Kazakhstan.calculate(series(dates, [1] * len(dates)), metric)


def test_regional_ranks(monkeypatch):
    ids = ["labor.employed", "labor.unemployed"]

    def panel(self, indicators, start, end, **kw):
        assert kw["regional"] and start == end == 2025
        return pd.DataFrame(
            {
                "date": ["2025"] * 4,
                "region": ["Astana", "Almaty", "Almaty Region", "Shymkent"],
                ids[0]: [2, 2, 8, 1],
                ids[1]: [1, None, 9, 5],
            }
        )

    monkeypatch.setattr(Kazakhstan, "panel", panel)
    with Kazakhstan() as kz:
        result = kz.compare_regions(
            ids, 2025, regions=["Астана", "Алматы қаласы", "Шымкент"]
        )
        assert result[ids[0] + "_rank"].tolist() == [1, 1, 3]
        assert pd.isna(result[ids[1] + "_rank"].iloc[1])
        with pytest.raises(ValueError):
            kz.compare_regions(ids, 2025, regions=["Almaty", "Алматы"])


def test_report_and_interfaces(monkeypatch, tmp_path, capsys):
    def get(self, dataset_id, **kwargs):
        frame = series(
            ["2023", "2024"], [100, None if dataset_id == "inflation" else 110]
        )
        frame.attrs.update(self.describe(dataset_id).model_dump())
        frame.attrs.update(source_updated=None, retrieved_at="2026-01-01", note="=1+2")
        return frame

    monkeypatch.setattr(Kazakhstan, "get", get)
    path = tmp_path / "economy.xlsx"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "qazdata",
            "report",
            "economy",
            "--start",
            "2023",
            "--end",
            "2024",
            "--output",
            str(path),
        ],
    )
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["file"] == str(path)
    wb = load_workbook(path)
    assert wb.sheetnames == ["Overview", "Annual data", "Sources", "Quality", "Checks"]
    assert wb["Overview"]["C6"].value == "2023"
    assert wb["Annual data"]["F3"].value is None
    assert wb["Quality"]["E2"].data_type == "s"
    assert len(wb["Overview"]._charts) == 2
    wb.close()
    assert len(
        json.loads((tmp_path / "economy.xlsx.meta.json").read_text())["series"]
    ) == len(ECONOMY)
    assert cli.main() == 2
    assert mcp.economy_report(2023, 2024)["total"] == 2
    assert mcp.analyze_series("population", "yoy")["rows"][1]["yoy"] == pytest.approx(
        10
    )


@pytest.mark.live
def test_live_economy(tmp_path):
    with Kazakhstan() as kz:
        df = kz.economy_report(2020, 2025, output=tmp_path / "economy.xlsx")
        assert all(df[key].notna().any() for key in ECONOMY)
        assert kz.analyze("population", "yoy").yoy.notna().any()


@pytest.mark.live
@pytest.mark.bns
def test_live_rankings():
    with Kazakhstan() as kz:
        df = kz.compare_regions(
            ["labor.employed", "labor.regional_unemployment"],
            2025,
            regions=["Алматы", "Астана"],
        )
        assert set(df.region) == {"Almaty", "Astana"}
        assert df["labor.employed_rank"].min() == 1


def test_pinned_analysis_and_cli_errors(monkeypatch, tmp_path, capsys):
    import httpx
    from test_sdk import fixture

    path = tmp_path / "study.sqlite"
    with Kazakhstan(
        warehouse=path,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=fixture("wb"))
        ),
    ) as kz:
        versions = kz.sync(["population"])

    def offline(*args, **kwargs):
        pytest.fail("Pinned calls must not fetch")

    monkeypatch.setattr(Kazakhstan, "get", offline)
    args = [
        "qazdata",
        "analyze",
        "population",
        "yoy",
        "--warehouse",
        str(path),
        "--versions",
    ]
    monkeypatch.setattr(sys, "argv", args + [json.dumps(versions)])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["rows"][1]["yoy"] == pytest.approx(0.1)
    monkeypatch.setattr(sys, "argv", args + ["{}"])
    assert cli.main() == 2


def test_housing_monthly_ranks(monkeypatch):
    def panel(self, indicators, start, end, **kw):
        return pd.DataFrame(
            {
                "date": ["2026-01", "2026-01", "2026-02", "2026-02"],
                "region": ["Astana", "Almaty"] * 2,
                "housing.rent": [100, 90, 80, 110],
                "housing.prices": [2, 3, 2, 4],
            }
        )

    monkeypatch.setattr(Kazakhstan, "panel", panel)
    result = mcp.rank_regions(
        ["housing.rent", "housing.prices"], 2026, ["Астана", "Алматы"]
    )
    assert [r["housing.rent_rank"] for r in result["rows"]] == [1, 2, 2, 1]


@pytest.mark.parametrize("suffix", ["", ".meta.json"])
def test_report_rejects_existing_output_before_fetch(tmp_path, monkeypatch, suffix):
    path = tmp_path / "report.xlsx"
    existing = tmp_path / (path.name + suffix)
    existing.write_text("keep")
    monkeypatch.setattr(
        Kazakhstan, "panel", lambda *a, **kw: pytest.fail("Unexpected download")
    )
    with Kazakhstan() as kz, pytest.raises(FileExistsError, match="new workbook"):
        kz.economy_report(output=path)
    assert existing.read_text() == "keep"


def test_cli_version(qazdata_command):
    import subprocess

    from qazdatakit import __version__

    assert (
        subprocess.check_output([qazdata_command, "--version"], text=True).strip()
        == f"QazDataKit {__version__}"
    )
