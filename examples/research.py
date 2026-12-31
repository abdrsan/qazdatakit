"""Live, non-publishing workflows. Run from the checkout with the export extra."""

from io import BytesIO

import pandas as pd

from qazdatakit import Kazakhstan
from qazdatakit.output import result

with Kazakhstan() as kz:
    # Compare current regions. Keep the historical South Kazakhstan row in the original.
    jobs = kz.panel(
        ["labor.employed", "labor.regional_unemployment"], 2024, 2025, regional=True
    )
    current = jobs[jobs.kato_current.notna()]
    assert current.groupby("date").region.nunique().eq(20).all()
    print(current[current.region == "Almaty"])
    # Rank only within the same city release. Equal prices share a rank.
    market = kz.panel(["housing.rent", "housing.prices"], 2026, 2026, regional=True)
    nov = market[market.date == "2026-11"].copy()
    nov["rent_rank"] = nov["housing.rent"].rank(method="min", ascending=False)
    print(nov.nsmallest(3, "rent_rank"))
    # Same country, annual labels. Blank UN benchmarks remain blank.
    panel = kz.panel(
        ["trade.exports", "population", "energy.primary", "labor.employed"], 2022, 2025
    )
    assert panel.attrs["series"]["trade.exports"]["unit"] == "current USD"
    assert panel.attrs["series"]["population"]["unit"] == "people"
    panel["exports_usd_per_person"] = panel["trade.exports"] / panel.population.where(
        panel.population > 0
    )
    print(panel.to_string(index=False))
    # Inspect the exact publisher values before quoting a statistic.
    gdp = kz.get("economy.gdp", start=2025, end=2025)
    print(gdp.raw_value.iloc[0], gdp.attrs["unit"], gdp.attrs["requests"])
    # Application payload and Arrow/Parquet round trip.
    deposits = kz.get("finance.deposits", region="Алматы")
    print(result(deposits, limit=1, offset=len(deposits) - 1)["rows"])
    packed = BytesIO()
    panel.to_parquet(packed, engine="pyarrow")
    restored = pd.read_parquet(packed, engine="pyarrow")
    pd.testing.assert_frame_equal(panel, restored)
    assert restored.attrs["series"] == panel.attrs["series"]
