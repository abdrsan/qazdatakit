import json
from pathlib import Path

import pytest

from qazdatakit import Atlas, DataError
from qazdatakit.atlas import change
from qazdatakit.geography import RECORDS


def test_atlas_ranges_and_ambiguity(tmp_path):
    a = Atlas(tmp_path)
    a.sources["kato.xlsx"] = {}
    a.places = {
        r[0]: {"code": r[0], "region": area, "kaz_name": r[1], "rus_name": r[2]}
        for area, r in RECORDS.items()
    }
    assert a.search("Алматы")["total"] == 2
    assert a.search("Алматы", area="Алматы облысы")["total"] == 1
    assert a.search("Алматы облысы")["rows"][0]["code"] == "190000000"
    assert a.search("7", limit=1, offset=1)["total"] == 3
    with pytest.raises(ValueError):
        a.search("7", limit=501)
    with pytest.raises(ValueError):
        a.compare(2025, 2025)
    with pytest.raises(ValueError):
        a.district("750000000", 2007, 2026)


def test_snapshot_drift(tmp_path):
    (tmp_path / "kato.xlsx").write_bytes(b"invalid")
    with pytest.raises(DataError):
        Atlas(tmp_path).search()
    data = json.loads((Path(__file__).parent / "fixtures" / "cpi").read_bytes())
    data[1][0]["countryiso3code"] = "other"
    (tmp_path / "cpi").write_text(json.dumps(data))
    with pytest.raises(DataError):
        Atlas(tmp_path).compare(2023, 2025)


def test_missing_cpi_and_unreported_values():
    a = Atlas()
    a.cpi = {2025: 10.0}
    with pytest.raises(DataError):
        a.compare(2023, 2025)
    assert change(None, 10) is None
    assert change(10, None) is None
    assert change(100, 121, 1.1 * 1.1) == 0


@pytest.mark.skipif(
    not all(
        (Path(".research") / name).is_file()
        for name in ("salary.xlsx", "pop.xlsx", "cpi", "kato.xlsx")
    ),
    reason="Private 2026 snapshot required",
)
def test_local_atlas():
    a = Atlas()
    assert a.search("Абайский район")["total"] == 4
    assert len(a.places) == 15575
    assert len(a.population) == 248
    assert a.district("751410000", 2024, 2026)["growth_pct"] == 5.99
    assert any(
        r["total"] is None and r["raw"]["total"] == "-"
        for p in a.population.values()
        for r in p.values()
    )
    r = a.compare(2024, 2025)
    assert len(r["rows"]) == 20 and r["national_salary_end"] == 443315
    assert sum(x["adjusted_pct"] > 0 for x in r["rows"]) == 5
    assert a.compare(2010, 2025)["boundary_review"]


def test_search_retains_ambiguous_names_and_order(tmp_path):
    a = Atlas(tmp_path)
    a.sources["kato.xlsx"] = {}
    a.places = {
        code: {"code": code, "region": "Astana", "kaz_name": "А-б", "rus_name": "А Б"}
        for code in ("710000001", "710000002")
    }
    page = a.search("А.Б", limit=1)
    assert page["total"] == 2
    page["rows"][0]["kaz_name"] = "edited"
    assert a.search("А-б")["rows"][0]["kaz_name"] == "А-б"
    assert a.search("аб", offset=1)["rows"][0]["code"] == "710000002"
    assert a.search("7100")["total"] == 2
