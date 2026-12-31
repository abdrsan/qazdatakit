import json
import sys

import pandas as pd
import pytest

from qazdatakit import cli, validate
from qazdatakit.catalog import CATALOG
from qazdatakit.output import export, read_csv_export


@pytest.mark.parametrize(
    "key,period,area,value",
    [
        ("labor.regional_unemployment", "2019", "Kazakhstan", 3.6),
        ("housing.rent", "2025-01", "Актобе", 3000),
        ("exchange_rates", "2025-01-01", "USD", 500),
    ],
)
def test_csv_scope(tmp_path, monkeypatch, capsys, key, period, area, value):
    dim = "currency" if key == "exchange_rates" else "region"
    f = pd.DataFrame({"date": [period], dim: [area], "value": [value]})
    f.attrs.update(
        CATALOG[key].model_dump(), columns=list(f), historical_selection=True
    )
    p = tmp_path / "data.csv"
    export(f, p)
    monkeypatch.setattr(sys, "argv", ["qazdata", "validate", str(p)])
    assert cli.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["scope"] == key
    if key.startswith("labor"):
        assert not report["ok"] and report["quality_flags"][0]["id"] == "KI-001"
    else:
        assert report["ok"]
    p.write_bytes(p.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="mismatch"):
        read_csv_export(str(p))
    p.with_name("data.csv.meta.json").unlink()
    assert not read_csv_export(str(p)).attrs


def test_owid_catalog():
    from qazdatakit.catalog import ENERGY_BOOK

    urls = [d.url for d in CATALOG.values() if d.source == "OWID Energy"]
    assert len(urls) == 21 and set(urls) == {ENERGY_BOOK.replace(".xlsx", ".csv")}
    assert ENERGY_BOOK.startswith("https://owid-public.owid.io/")


def test_owid_sheet():
    from io import BytesIO

    from openpyxl import Workbook

    from qazdatakit import DataError
    from qazdatakit.connectors.international import energy_metadata

    book = Workbook()
    sheet = book.create_sheet("metadata")
    sheet.append(["column", "title", "description", "unit", "source"])
    buffer = BytesIO()
    book.save(buffer)
    assert (
        energy_metadata(buffer.getvalue()).strip()
        == "column,title,description,unit,source"
    )
    with pytest.raises(DataError):
        energy_metadata(b"PKbroken")


@pytest.mark.parametrize("regional", [True, False])
def test_wide(regional):
    frame = pd.DataFrame(
        {"date": ["2024"] * 2, "population": [1, -1], "inflation": [-1, float("inf")]}
    )
    frame.attrs["series"] = {"population": {}, "inflation": {}}
    if regional:
        frame["region"] = ["Astana", "Astana"]
        frame.attrs["geography"] = "regions"
    assert validate(frame).issues == {
        "non_unique": 1,
        "non_positive.population": 1,
        "non_finite.inflation": 1,
    }
    assert validate(frame.iloc[:1]).ok


def test_slice_flags():
    from qazdatakit.output import result
    from qazdatakit.quality import apply_flags

    f = pd.DataFrame(
        {"date": ["2025", "2019"], "region": ["Kazakhstan"] * 2, "value": [4.5, 3.6]}
    )
    f.attrs["id"] = "labor.regional_unemployment"
    f.attrs["frequency"] = "annual"
    f.attrs["historical_selection"] = True
    apply_flags(f, "warn")
    assert validate(f.iloc[:1]).ok
    assert result(f.iloc[1:])["metadata"]["quality_flags"][0]["rows"] == [0]
    assert f.attrs["quality_flags"][0]["rows"] == [1]
    assert validate(apply_flags(f, "raw")).ok


@pytest.mark.parametrize("key,row", [("population_recast", 16), ("salary", 17)])
def test_revision(key, row):
    from datetime import datetime

    from openpyxl import Workbook

    from qazdatakit import DataError
    from qazdatakit.connectors.workbooks import _revision

    m = Workbook().active
    m[f"A{row}"] = "Дата следующей актуализации:"
    m[f"B{row}"] = datetime(2026, 4, 30)
    assert _revision(m, key) is None
    m[f"A{row}"] = "Дата последней актуализации: "
    assert _revision(m, key) == "2026-04-30"
    m[f"B{row}"] = "unknown"
    with pytest.raises(DataError):
        _revision(m, key)


@pytest.mark.parametrize("bounds", [{"start": 1960}, {"end": 1999}])
def test_partial_page(tmp_path, monkeypatch, bounds):
    from qazdatakit import Kazakhstan

    monkeypatch.chdir(tmp_path)
    folder = tmp_path / ".research" / "wdi"
    folder.mkdir(parents=True)
    d = CATALOG["economy.gdp"]
    meta = {
        "page": 1,
        "pages": 2,
        "per_page": 2,
        "total": 4,
        "sourceid": "2",
        "lastupdated": "2025-01-01",
    }
    rows = [
        {
            "countryiso3code": "KAZ",
            "country": {"value": "Kazakhstan"},
            "indicator": {"id": d.indicator},
            "date": y,
            "value": 1,
        }
        for y in ("2024", "2023")
    ]
    (folder / (d.indicator + ".json")).write_text(json.dumps([meta, rows]))
    with Kazakhstan(snapshot=True) as k:
        with pytest.raises(ValueError, match="2023–2024"):
            k.get(d.id, **bounds)
        assert len(k.get(d.id, start=2023)) == 2


def test_bad_region():
    from qazdatakit import Kazakhstan

    with Kazakhstan() as k, pytest.raises(ValueError, match="region as a string"):
        k.get("regional_population", region=123)


@pytest.mark.parametrize(
    "name,city",
    [
        ("Aktobe", "Актобе"),
        ("Актобе қаласы", "Актобе"),
        ("Ақтөбе қаласы", "Актобе"),
        ("Kostanay", "Костанай"),
        ("Қостанай қаласы", "Костанай"),
        ("Костанай", "Костанай"),
    ],
)
def test_housing_alias(name, city):
    from qazdatakit.connectors.regional import housing_city
    from qazdatakit.normalization import region

    assert housing_city(name) == city
    assert region("Aktobe") == "Aktobe"
    with pytest.raises(ValueError, match="Костанай"):
        housing_city("Костанайская область")


@pytest.mark.parametrize("with_metadata", [False, True])
def test_csv_missing_year_preserves_other_periods(
    tmp_path, monkeypatch, capsys, with_metadata
):
    frame = pd.DataFrame(
        {
            "date": ["2019", None, "2021"],
            "region": ["Kazakhstan"] * 3,
            "value": [3.6, 4.0, 5.0],
        }
    )
    if with_metadata:
        frame.attrs.update(
            CATALOG["labor.regional_unemployment"].model_dump(),
            columns=list(frame),
            historical_selection=True,
        )
    path = tmp_path / "years.csv"
    export(frame, path)
    monkeypatch.setattr(sys, "argv", ["qazdata", "validate", str(path)])
    assert cli.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["issues"]["missing.date"] == 1
    assert "invalid_date" not in report["issues"]
    assert report["latest"] == report["latest_value_period"] == "2021"
    flags = report["quality_flags"]
    if with_metadata:
        assert any(f["id"] == "KI-001" and f["rows"] == [0] for f in flags)
    else:
        assert not flags


@pytest.mark.parametrize("dtype", ["bool", "boolean"])
def test_boolean_population_csv(tmp_path, monkeypatch, capsys, dtype):
    frame = pd.DataFrame(
        {"date": ["2020", "2021"], "value": pd.Series([False, True], dtype=dtype)}
    )
    frame.attrs.update(
        CATALOG["population"].model_dump(),
        columns=list(frame),
        historical_selection=True,
    )
    report = validate(frame)
    assert report.issues["invalid_number"] == 2
    assert report.latest_value_period is None
    assert "non_positive" not in report.issues
    path = tmp_path / "population.csv"
    export(frame, path)
    monkeypatch.setattr(sys, "argv", ["qazdata", "validate", str(path)])
    assert cli.main() == 0
    saved = json.loads(capsys.readouterr().out)
    assert saved["issues"] == report.issues
    assert saved["latest_value_period"] is None


def test_mixed_boolean_is_not_an_observation():
    frame = pd.DataFrame({"date": ["2020", "2021"], "value": [12, True]})
    report = validate(frame, max_change=0.1)
    assert report.issues == {"invalid_number": 1, "latest_without_value": 1}
    assert report.latest_value_period == "2020"
    assert frame.value.iloc[1] is True
    panel = frame.rename(columns={"value": "population"})
    panel.attrs["series"] = {"population": {}}
    assert validate(panel).issues["invalid_number.population"] == 1


def test_csv_kato_text_with_missing_code(tmp_path):
    frame = pd.DataFrame(
        {
            "date": ["2019", "2019"],
            "region": ["Kazakhstan", "Almaty"],
            "kato_current": [None, "750000000"],
            "value": [3.6, 1.0],
        }
    )
    frame.attrs.update(id="labor.regional_unemployment", columns=list(frame))
    path = tmp_path / "labour.csv"
    export(frame, path)
    restored = read_csv_export(str(path))
    assert restored.kato_current.iloc[1] == "750000000"
    assert pd.isna(restored.kato_current.iloc[0])
    assert "KI-001" in {flag["id"] for flag in restored.attrs["quality_flags"]}


def test_csv_fx_lexical_precision(tmp_path):
    frame = pd.DataFrame(
        {
            "date": ["2025-01-01"],
            "currency": ["USD"],
            "value": [297.92],
            "raw_value": ["297.9200"],
        }
    )
    frame.attrs.update(id="exchange_rates", columns=list(frame))
    path = tmp_path / "rates.csv"
    export(frame, path)
    restored = read_csv_export(str(path))
    assert restored.raw_value.iloc[0] == "297.9200"
    assert restored.value.iloc[0] == 297.92


@pytest.mark.parametrize("metadata", [None, {}, {"quality_flags": []}])
def test_require_csv_metadata(tmp_path, metadata, monkeypatch, capsys):
    path = tmp_path / "data.csv"
    path.write_text("date,region,value\n2019,Kazakhstan,3.6\n", encoding="utf-8")
    if metadata is not None:
        path.with_suffix(".csv.meta.json").write_text(
            json.dumps(metadata), encoding="utf-8"
        )
    args = ["qazdata", "validate", str(path)]
    monkeypatch.setattr(sys, "argv", args)
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["scope"] == "generic"
    args.append("--require-metadata")
    assert cli.main() == 2
    result = capsys.readouterr()
    assert not result.out and ".meta.json" in json.loads(result.err)["error"]


@pytest.mark.parametrize("panel", [False, True])
@pytest.mark.parametrize("value,expected", [(3.6, 1), (4.8, 0)])
def test_csv_quality_exit(tmp_path, monkeypatch, capsys, panel, value, expected):
    key = "labor.regional_unemployment"
    frame = pd.DataFrame({"date": ["2019"], "region": ["Kazakhstan"], "value": [value]})
    if panel:
        frame = frame.rename(columns={"value": key})
        frame.attrs.update(series={key: {}}, frequency="annual", geography="regional")
    else:
        frame.attrs.update(id=key, columns=list(frame), historical_selection=True)
    path = tmp_path / "selection.csv"
    export(frame, path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["qazdata", "validate", str(path), "--require-metadata", "--fail-on-issues"],
    )
    assert cli.main() == expected
    result = capsys.readouterr()
    assert not result.err
    report = json.loads(result.out)
    assert report["scope"] == ("panel" if panel else key)
    assert report["ok"] == (expected == 0)
    if expected:
        assert report["quality_flags"][0]["id"] == "KI-001"


@pytest.mark.parametrize(
    "dimension,labels", [("currency", ["USD", "EUR"]), ("region", ["Astana", "Almaty"])]
)
def test_latest_group_coverage(dimension, labels):
    frame = pd.DataFrame({"date": ["2023", "2025"], dimension: labels, "value": [1, 2]})
    default = validate(frame)
    assert default.ok
    assert default.missing_latest_groups == labels[:1]
    checked = validate(frame, require_latest_groups=True)
    assert checked.issues == {"missing_latest_groups": 1}
    assert checked.stale is None
    assert validate(frame.iloc[:1], require_latest_groups=True).ok


def test_missing_latest_panel_csv(tmp_path, monkeypatch, capsys):
    frame = pd.DataFrame(
        {
            "date": ["2025", "2023", "2025"],
            "region": ["Astana", "Almaty", "Shymkent"],
            "labor.employed": [1, 2, 3],
            "labor.unemployed": [None, 4, 5],
        }
    )
    frame.attrs.update(
        series={"labor.employed": {}, "labor.unemployed": {}},
        frequency="annual",
        geography="regional",
    )
    path = tmp_path / "panel.csv"
    export(frame, path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "qazdata",
            "validate",
            str(path),
            "--require-metadata",
            "--require-latest-groups",
            "--fail-on-issues",
        ],
    )
    assert cli.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["issues"]["missing_latest_groups.labor.employed"] == 1
    assert report["issues"]["missing_latest_groups.labor.unemployed"] == 2
    assert report["series_freshness"]["labor.unemployed"]["missing_latest_groups"] == [
        "Almaty",
        "Astana",
    ]


def test_latest_group_coverage_invalid_and_missing():
    frame = pd.DataFrame(
        {
            "date": ["bad", "2025", "2024", "2025"],
            "currency": ["AAA", "BBB", "CCC", "DDD"],
            "value": [1, float("inf"), 3, 4],
        }
    )
    report = validate(frame, require_latest_groups=True)
    assert report.missing_latest_groups == ["AAA", "BBB", "CCC"]
    assert report.issues["invalid_date"] == 1
    assert not validate(frame.iloc[:1]).missing_latest_groups


def test_internal_period_gaps_by_region():
    frame = pd.DataFrame(
        {
            "region": ["Astana", "Almaty", "Astana", "Almaty", "Astana"],
            "date": ["2025", "2022", "2021", "2023", "2024"],
            "value": [10, 1, 0, 2, 9],
        }
    )
    report = validate(frame)
    assert report.ok
    assert report.model_dump()["period_gaps"] == [
        {"group": "Astana", "after": "2021", "before": "2024", "missing": 2}
    ]
    assert validate(frame, require_continuous=True).issues == {"missing_periods": 2}


@pytest.mark.parametrize(
    "dates",
    [["2024-11", "2024-12", "2025-02"], ["2024-11-30", "2024-12-31", "2025-02-28"]],
)
def test_monthly_gaps(dates):
    frame = pd.DataFrame({"date": dates, "value": [1, float("inf"), 2]})
    frame.attrs.update(frequency="monthly")
    assert validate(frame, require_continuous=True).issues["missing_periods"] == 2


@pytest.mark.parametrize(
    "frequency,dates",
    [("annual benchmarks", ["2015", "2020"]), ("daily", ["2025-01-03", "2025-01-06"])],
)
def test_skip_irregular_intervals(frequency, dates):
    frame = pd.DataFrame({"date": dates, "value": [1, 2]})
    frame.attrs.update(frequency=frequency)
    assert not validate(frame).period_gaps


def test_panel_continuity_csv(tmp_path, monkeypatch, capsys):
    frame = pd.DataFrame(
        {"date": ["2020", "2023"], "population": [1, 2], "energy.primary": [1, 2]}
    )
    frame.attrs.update(
        series={"population": {}, "energy.primary": {"frequency": "annual benchmarks"}},
        frequency="annual",
    )
    path = tmp_path / "panel.csv"
    export(frame, path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["qazdata", "validate", str(path), "--require-continuous", "--fail-on-issues"],
    )
    assert cli.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["issues"] == {"missing_periods.population": 2}
    assert report["series_freshness"]["population"]["period_gaps"][0]["missing"] == 2
    assert not report["series_freshness"]["energy.primary"]["period_gaps"]
