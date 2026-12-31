"""Reviewed names from the bundled current KATO reference."""

import pytest

from qazdatakit.geography import RECORDS, current_kato
from qazdatakit.normalization import region


@pytest.mark.parametrize("name,entry", RECORDS.items())
def test_kazakh_top_level_label(name, entry):
    code, kazakh, _ = entry
    assert region(kazakh) == name
    assert current_kato(kazakh) == code


@pytest.mark.parametrize(
    "city,oblast,city_name,oblast_name",
    [
        ("Алматы қаласы", "Алматы облысы", "Almaty", "Almaty Region"),
        ("Алматы қ.", "Алматы облысы", "Almaty", "Almaty Region"),
    ],
)
def test_city_and_oblast_remain_distinct(city, oblast, city_name, oblast_name):
    assert region(city) == city_name
    assert region(oblast) == oblast_name
    assert current_kato(city) == "750000000"
    assert current_kato(oblast) == "190000000"
    assert current_kato(city) != current_kato(oblast)
