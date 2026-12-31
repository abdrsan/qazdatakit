"""Connector-level tests for the BNS workbook table parsers.

Tables are synthetic: shapes mirror the publisher layout, values are invented.
"""

import pytest

from qazdatakit import DataError
from qazdatakit.connectors.workbooks import population, salaries


def _salary_table():
    t = [tuple([None] * 20) for _ in range(10)]
    t[2] = (None, None) + tuple(range(2010, 2026))
    t[3] = (None, None) + ("за год",) * 16
    t[5] = ("Республика Казахстан", None) + tuple(
        100_000 + i * 5_000 for i in range(16)
    )
    t[6] = ("Акмолинская область", None) + tuple(90_000 + i * 4_000 for i in range(16))
    return t


def test_salaries_national():
    rows = salaries(_salary_table(), "Kazakhstan")
    assert len(rows) == 16
    assert rows[0]["date"] == "2010" and rows[0]["value"] == 100_000
    assert rows[-1]["date"] == "2025" and rows[-1]["value"] == 175_000
    assert rows[0]["observation_status"] == "reported"
    assert rows[0]["raw_region"] == "Республика Казахстан"


def test_salaries_region_and_markers():
    t = _salary_table()
    row = list(t[6])
    row[3] = "х"  # confidential marker for 2011
    t[6] = tuple(row)
    rows = salaries(t, "Akmola")
    assert rows[1]["value"] is None
    assert rows[1]["observation_status"] == "confidential"
    assert rows[1]["raw_value"] == "х"


def test_salaries_missing_year():
    t = _salary_table()
    t[2] = (None, None) + tuple(range(2010, 2025)) + (None,)  # 15 years only
    t[3] = (None, None) + ("за год",) * 16
    with pytest.raises(DataError):
        salaries(t, "Kazakhstan")


def test_salaries_ambiguous_region():
    t = _salary_table()
    t[7] = t[6]  # duplicate Akmola row
    with pytest.raises(DataError):
        salaries(t, "Akmola")


def _population_table():
    t = [tuple([None] * 6) for _ in range(28)]
    t[4] = ("Код КАТО", None, "2009", "2010", "2011")
    t[5] = (None, "Все население")
    t[6] = (None, "Республика Казахстан", 16_000_000, 16_100_000, 16_200_000)
    t[10] = (110000000, "Акмолинская область", 700_000, 701_000, 702_000)
    return t


def test_population_national():
    rows = population(_population_table(), "Kazakhstan", "2009-2011")
    assert [r["date"] for r in rows] == ["2009", "2010", "2011"]
    assert rows[0]["value"] == 16_000_000
    assert rows[0]["kato"] == "national"


def test_population_regional_kato():
    rows = population(_population_table(), "Akmola", "2009-2011")
    assert rows[0]["region"] == "Akmola"
    assert rows[0]["value"] == 700_000
    assert rows[0]["kato"] == "110000000"


def test_population_layout_changed():
    t = _population_table()
    t[4] = ("CHANGED", None, "2009", "2010", "2011")
    with pytest.raises(DataError):
        population(t, "Kazakhstan", "2009-2011")


def test_population_year_header_changed():
    t = _population_table()
    t[4] = ("Код КАТО", None, "2009", "2099", "2011")
    with pytest.raises(DataError):
        population(t, "Kazakhstan", "2009-2011")


def test_population_no_unique_region():
    with pytest.raises(DataError):
        population(_population_table(), "Pavlodar", "2009-2011")
