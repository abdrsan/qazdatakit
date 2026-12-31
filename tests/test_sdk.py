import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pandas as pd
import pytest

from qazdatakit import DataError, Kazakhstan, validate
from qazdatakit.normalization import number, region
from qazdatakit.output import export, result


def fixture(name):
    return (Path(__file__).parent / "fixtures" / name).read_bytes()


def client(name):
    return Kazakhstan(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=fixture(name))
        )
    )


def test_nominal():
    with client("past") as kz:
        df = kz.finance.exchange_rates("2024-01-15", "uzs")
        assert df.iloc[0].value == 0.041 and df.iloc[0].nominal == 100
        assert df.raw_value.tolist() == ["4.10"]
        assert validate(df).stale is None
        assert validate(df, max_age_days=7, today=date(2025, 1, 1)).stale
        assert "fdate=15.01.2024" in next(iter(df.attrs["requests"]))
        with pytest.raises(DataError):
            kz.finance.exchange_rates("2024-01-16")


def test_future():
    with client("nb") as kz:
        df = kz.finance.exchange_rates(currency="USD")
        assert validate(df, today=date(2026, 12, 26)).issues == {"future_period": 1}


def test_world_bank():
    with client("wb") as kz:
        df = kz.demographics.population(2024, 2025)
        assert df.value.tolist() == [10640000, 10650000]
        assert result(df, 1, 1)["rows"][0]["date"] == "2025"
        assert validate(df).ok
        with pytest.raises(DataError):
            kz.economy.inflation()
    with client("cpi") as kz:
        df = kz.economy.inflation()
        assert validate(df).issues["missing.value"] == 34
        assert result(df)["rows"][0]["value"] is None


def test_pages():
    def serve(req):
        meta, rows = json.loads(fixture("wb"))
        page = int(req.url.params["page"])
        meta.update(page=page, pages=2)
        return httpx.Response(200, json=[meta, rows[(page - 1) * 33 : page * 33]])

    with Kazakhstan(transport=httpx.MockTransport(serve)) as kz:
        df = kz.get("population")
        assert len(df) == 66 and len(df.attrs["requests"]) == 2


def test_city():
    with client("bns") as kz:
        city = kz.demographics.regional_population("Алматы қаласы", 2025)
        assert city.value.tolist() == [2166647]
        assert city.raw_region.tolist() == ["Г.АЛМАТЫ"]
        assert kz.get(
            "regional_population", region="Almaty Region"
        ).term_id.unique().tolist() == [250502]
        assert region("Нұр-Сұлтан") == region("г. Астана") == "Astana"
        assert region("ЮКО") != region("Turkestan")
        assert region("Unknown") is None


def test_numbers():
    assert number("1 234,56") == Decimal("1234.56")
    with pytest.raises(ValueError):
        number("1 23,5")


def test_validation():
    df = pd.DataFrame(
        {"date": ["bad", "bad"], "value": ["x", "x"], "region": ["?", "?"]}
    )
    before = df.copy()
    report = validate(df, unique=("date",), required=("currency",))
    assert report.issues == {
        "duplicates": 1,
        "non_unique": 1,
        "invalid_number": 2,
        "invalid_date": 2,
        "unknown_region": 2,
        "missing_column.currency": 1,
    }
    pd.testing.assert_frame_equal(df, before)
    with client("wb") as kz:
        df = kz.get("population")
        df.loc[0, "value"] = -1
        assert validate(df).issues["non_positive"] == 1
        assert validate(df.drop(columns="region")).issues["schema_changed"]


def test_retry_cache(monkeypatch):
    calls = []
    monkeypatch.setattr("qazdatakit.transport.sleep", lambda _: None)

    def serve(req):
        calls.append(req)
        if len(calls) == 1:
            raise httpx.ReadTimeout("timeout")
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(200, content=fixture("wb"))

    with Kazakhstan(transport=httpx.MockTransport(serve)) as kz:
        a = kz.get("population")
        assert a.attrs == kz.get("population").attrs and len(calls) == 3
        assert kz.health("population")["available"] and len(calls) == 4


@pytest.mark.parametrize(
    "status,body",
    [(200, b"<html/>"), (200, b"<rates>"), (403, b""), (302, b""), (429, b"")],
)
def test_broken(status, body):
    def serve(req):
        return httpx.Response(
            status,
            content=body,
            headers={"Location": "https://example.com/", "Retry-After": "120"},
        )

    with Kazakhstan(transport=httpx.MockTransport(serve), retries=0) as kz:
        assert not kz.health("exchange_rates")["available"]


@pytest.mark.parametrize("ext", ["csv", "json", "parquet", "xlsx"])
def test_export(tmp_path, ext):
    with client("past") as kz:
        df = kz.finance.exchange_rates("2024-01-15")
        dest = tmp_path / f"test.{ext}"
        export(df, dest)
        restored = getattr(pd, "read_" + ("excel" if ext == "xlsx" else ext))(dest)
        assert restored.currency.tolist() == df.currency.tolist()


@pytest.mark.parametrize(
    "args", [{"region": "unknown"}, {"start": 2023, "end": 2020}, {"on": "bad"}]
)
def test_bad_filter(args):
    with client("bns") as kz, pytest.raises(ValueError):
        kz.get("regional_population", **args)


def test_kato():
    from qazdatakit.geography import RECORDS, current_kato

    assert len(RECORDS) == 20
    for name, (code, kk, ru) in RECORDS.items():
        assert current_kato(name) == current_kato(kk) == current_kato(ru) == code
    assert current_kato("ЮКО") is None
    assert current_kato("Алматы") == "750000000"
    assert current_kato("Алматы облысы") == "190000000"


def test_polars():
    import polars as pl

    with client("wb") as kz:
        df = kz.demographics.population(start=2024)
        assert pl.from_pandas(df).height == 2


def test_failure_classification():
    with client("nb") as kz:
        assert kz.health("population")["status"] == "contract_failed"
    with Kazakhstan(
        transport=httpx.MockTransport(lambda req: httpx.Response(403))
    ) as kz:
        assert kz.health("population")["status"] == "fetch_failed"


def test_bns_redirect():
    def serve(req):
        if req.url.path.startswith("/api/"):
            return httpx.Response(
                302, headers={"location": "https://stat.gov.kz:443/upload/table.json"}
            )
        return httpx.Response(200, content=fixture("bns"))

    with Kazakhstan(transport=httpx.MockTransport(serve)) as kz:
        assert kz.health("regional_population")["status"] == "ok"


def test_export_preserves_existing(tmp_path):
    path = tmp_path / "out.csv"
    path.write_text("keep")
    with client("wb") as kz, pytest.raises(FileExistsError):
        export(kz.get("population"), path)
    assert path.read_text() == "keep"


@pytest.mark.parametrize("gap", [None, "bad", float("inf")])
def test_freshness_uses_finite_observation(gap):
    df = pd.DataFrame(
        {"date": ["2025", None, "2020", "bad"], "value": [gap, 7, 0, 8]},
        index=[1, 1, 3, 4],
    )
    df.attrs.update(id="inflation", frequency="annual")
    before = df.copy()
    report = validate(df, today=date(2026, 12, 26))
    assert report.latest == "2025"
    assert report.latest_value_period == "2020"
    assert report.stale and report.issues["latest_without_value"] == 1
    assert report.issues["invalid_date"] == 1
    pd.testing.assert_frame_equal(df, before)
    df.attrs["historical_selection"] = True
    assert validate(df).stale is None


def test_unknown_age_and_date_only():
    df = pd.DataFrame({"date": ["2020"], "value": pd.array([None], dtype="Int64")})
    report = validate(df, max_age_days=7, today=date(2026, 12, 26))
    assert report.latest_value_period is None and report.stale is None
    assert report.issues["latest_without_value"]
    assert validate(df[["date"]], max_age_days=7, today=date(2026, 12, 26)).stale


def test_recast_reference_date_and_domain():
    df = pd.DataFrame({"date": ["2026"], "value": [1]})
    df.attrs.update(id="population_recast", frequency="annual")
    assert validate(df, today=date(2026, 1, 1)).ok
    assert validate(df, today=date(2025, 12, 31)).issues == {"future_period": 1}
    assert validate(df, today=date(2026, 1, 3), max_age_days=1).stale
    df["value"] = [-1.5]
    assert validate(df, today=date(2026, 1, 1)).issues == {
        "non_positive": 1,
        "fractional": 1,
    }


@pytest.mark.parametrize("dataset", ["salary", "population_recast"])
def test_invalid_workbook(dataset):
    with client("wb") as kz, pytest.raises(DataError, match="workbook contract failed"):
        kz.get(dataset)


def test_export_preserves_existing_metadata(tmp_path):
    path = tmp_path / "out.csv"
    meta = tmp_path / "out.csv.meta.json"
    meta.write_text("keep")
    with client("wb") as kz, pytest.raises(FileExistsError):
        export(kz.get("population"), path)
    assert meta.read_text() == "keep"
    assert not path.exists()


@pytest.mark.parametrize("dtype", ["string", "object", "category"])
def test_csv_text_cells(tmp_path, dtype):
    import csv

    values = ["=1+1", "  @name", "\t+1", "-text", "Алматы, Қазақша"]
    frame = pd.DataFrame({"=label": pd.Series(values, dtype=dtype), "value": -2})
    path = tmp_path / "table.csv"
    export(frame, path)
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[0] == ["'=label", "value"]
    assert rows[1:] == [["'" + v, "-2"] for v in values[:-1]] + [[values[-1], "-2"]]
    assert frame["=label"].tolist() == values


def test_excel_preserves_literal_text(tmp_path):
    from openpyxl import load_workbook

    path = tmp_path / "table.xlsx"
    boundary = "Қ" * 32767
    export(
        pd.DataFrame(
            {"=label": ["=1+1", "#N/A", "#VALUE!", boundary], "#REF!": [-2, 0, 1, 2]}
        ),
        path,
    )
    book = load_workbook(path)
    try:
        sheet = book.active
        assert [(sheet[k].value, sheet[k].data_type) for k in ("A1", "A2", "B2")] == [
            ("=label", "s"),
            ("=1+1", "s"),
            (-2, "n"),
        ]
        assert sheet["A5"].value == boundary
        for key, text in (("A3", "#N/A"), ("A4", "#VALUE!"), ("B1", "#REF!")):
            assert (sheet[key].value, sheet[key].data_type) == (text, "s")
    finally:
        book.close()


@pytest.mark.parametrize("header", [False, True])
def test_excel_rejects_truncated_text(tmp_path, header):
    path = tmp_path / "long.xlsx"
    text = "Қ" * 32768
    frame = pd.DataFrame({text if header else "raw_value": ["ok" if header else text]})
    frame.attrs["id"] = "population"
    with pytest.raises(ValueError, match="32767"):
        export(frame, path)
    assert not path.exists()
    assert not Path(str(path) + ".meta.json").exists()


def test_export_refuses_unrelated_sidecar_without_attrs(tmp_path):
    path = tmp_path / "out.json"
    meta = tmp_path / "out.json.meta.json"
    meta.write_text("keep")
    with pytest.raises(FileExistsError):
        export(pd.DataFrame({"value": [1]}), path)
    assert not path.exists() and meta.read_text() == "keep"


def test_export_metadata_failure_leaves_no_files(tmp_path):
    frame = pd.DataFrame({"value": [1]})
    frame.attrs["cycle"] = frame.attrs
    with pytest.raises(ValueError, match="Circular"):
        export(frame, tmp_path / "out.json")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name,on", [("nb", None), ("past", "2024-01-15")])
@pytest.mark.parametrize("bad", [b"0", b"-1", b"9" * 400, b"duplicate"])
def test_invalid_quote_rejected_before_currency_filter(name, on, bad):
    body = fixture(name)
    if bad == b"duplicate":
        body = body.replace(b">AUD<", b">USD<")
    else:
        body = body.replace(b"320.50" if name == "nb" else b"305.50", bad)
    with (
        Kazakhstan(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, content=body))
        ) as kz,
        pytest.raises(DataError, match="FX"),
    ):
        kz.get("exchange_rates", on=on, currency="UZS")


@pytest.mark.parametrize(
    "dimension,dataset,first,second",
    [
        ("currency", "exchange_rates", "USD", "EUR"),
        ("region", "regional_population", "Astana", "Almaty"),
    ],
)
def test_group_freshness(dimension, dataset, first, second):
    frame = pd.DataFrame(
        {
            dimension: [first, second, first, second],
            "date": ["2026-01-15", "2026-01-15", "2026-01-01", "2026-01-02"],
            "value": [None, 2, 1, float("inf")],
        },
        index=[3, 3, 2, 1],
    )
    frame.attrs["id"] = dataset
    report = validate(frame, today=date(2026, 1, 16))
    assert report.stale is False
    assert report.issues["stale_groups"] == 1
    assert report.freshness[first].latest_value_period == "2026-01-01"
    assert report.freshness[first].latest == "2026-01-15"
    assert report.freshness[second].stale is False
    frame.attrs["historical_selection"] = True
    assert validate(frame).freshness[first].stale is None
    assert (
        validate(frame, today=date(2026, 1, 16), max_age_days=7).freshness[first].stale
    )


def test_group_without_observations():
    frame = pd.DataFrame(
        {
            "currency": ["USD", "EUR", "EUR"],
            "date": ["2026", "2026", "bad"],
            "value": [1, None, 2],
        }
    )
    report = validate(frame, max_age_days=7)
    assert report.freshness["EUR"].latest_value_period is None
    assert report.freshness["EUR"].stale is None
    assert report.issues["groups_without_values"] == 1


@pytest.mark.parametrize(
    ("frequency", "periods"),
    [("annual", ["2023", "2025"]), ("monthly", ["2025-08", "2025-12"])],
)
def test_panel_series_freshness(frequency, periods):
    panel = pd.DataFrame(
        {
            "date": periods[::-1],
            "population": [None, 100],
            "inflation": [2, 1],
            "empty": [None, float("inf")],
        }
    )
    panel.attrs.update(
        frequency=frequency,
        series={key: {} for key in ("population", "inflation", "empty")},
    )
    if frequency == "monthly":
        panel["region"] = "Astana"
        panel.attrs["geography"] = "Kazakhstan and cities"
    today = date(2026, 1, 1)
    default = validate(panel, today=today)
    assert default.series_freshness["population"].stale is None
    report = validate(panel, today=today, max_age_days=40)
    assert report.series_freshness["population"].latest == periods[1]
    assert report.series_freshness["population"].latest_value_period == periods[0]
    assert report.series_freshness["population"].stale is True
    assert report.series_freshness["inflation"].stale is False
    assert report.series_freshness["empty"].stale is None
    assert report.issues["stale_period.population"] == 1
    assert report.issues["latest_without_value.empty"] == 1
    assert report.issues["non_finite.empty"] == 1
    assert (
        report.model_dump()["series_freshness"]["inflation"]["latest_value_period"]
        == periods[1]
    )
