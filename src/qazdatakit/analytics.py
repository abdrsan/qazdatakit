"""Exact-calendar calculations on normalized annual and monthly observations."""

import re
from math import isfinite
from statistics import fmean

import pandas as pd

METRICS = ("yoy", "mom", "change", "pp", "moving_average", "index", "cagr")
ECONOMY = (
    "population",
    "economy.gdp",
    "economy.gdp_per_capita",
    "economy.gdp_growth",
    "inflation",
)


def calculate(
    frame: pd.DataFrame, metric: str, *, periods: int = 3, base: str | None = None
) -> pd.DataFrame:
    """Append one derived column without replacing publisher values or evidence."""
    freq = frame.attrs.get("frequency")
    if freq not in ("annual", "monthly") or metric not in METRICS:
        raise ValueError("Choose a supported metric and annual or monthly observations")
    if metric == "mom" and freq != "monthly":
        raise ValueError("MoM requires monthly observations")
    unit = str(frame.attrs.get("unit", ""))
    if metric == "pp" and "%" not in unit:
        raise ValueError("Percentage points require a percentage series")
    if metric != "moving_average" and periods != 3:
        raise ValueError("Only moving_average accepts periods")
    if type(periods) is not int or not 1 <= periods <= 1200:
        raise ValueError("Choose 1..1200 periods")
    if not {"date", "value"} <= set(frame) or metric in frame:
        raise ValueError("Expected date, value and no existing metric column")
    annual = freq == "annual"
    scale = 1 if annual else 12

    def ordinal(label: str) -> int:
        if not isinstance(label, str) or not re.fullmatch(
            r"[0-9]{4}" if annual else r"[0-9]{4}-(0[1-9]|1[0-2])", label
        ):
            raise ValueError("Expected YYYY for annual or YYYY-MM for monthly data")
        return int(label[:4]) * scale + (0 if annual else int(label[5:]) - 1)

    if metric not in ("index", "cagr") and base is not None:
        raise ValueError("Only index and cagr accept a base")
    anchor = ordinal(base) if base is not None else None
    if metric == "index" and anchor is None:
        raise ValueError("Specify a base period for index")
    keys = [k for k in ("region", "currency") if k in frame]
    work = frame.reset_index(drop=True)
    out = frame.copy()
    values = [float("nan")] * len(work)
    for _, group in (
        work.groupby(keys, dropna=False, sort=False) if keys else [(None, work)]
    ):
        observations: dict[int, float] = {}
        dates = [ordinal(label) for label in group["date"]]
        if len(set(dates)) != len(dates):
            raise ValueError("Ambiguous period within a series")
        for t, value in zip(dates, group["value"]):
            if pd.notna(value):
                if isinstance(value, bool) or not isfinite(float(value)):
                    raise ValueError("Expected finite numeric values")
                observations[t] = float(value)
        if not observations:
            continue
        first = min(observations) if anchor is None else anchor
        for pos, t in zip(group.index, dates):
            if t not in observations:
                continue
            current = observations[t]
            ref = (
                first
                if metric in ("index", "cagr")
                else t - (scale if metric == "yoy" else 1)
            )
            prior = observations.get(ref)
            if metric == "moving_average":
                window = range(t - periods + 1, t + 1)
                if all(i in observations for i in window):
                    values[pos] = fmean(observations[i] for i in window)
            elif prior is not None:
                if metric in ("change", "pp"):
                    values[pos] = current - prior
                elif prior > 0:
                    if metric == "index":
                        values[pos] = 100 * current / prior
                    elif metric == "cagr":
                        if t > first and current > 0:
                            try:
                                values[pos] = 100 * (
                                    (current / prior) ** (scale / (t - first)) - 1
                                )
                            except OverflowError as exc:
                                raise ValueError("CAGR out of range") from exc
                    else:
                        values[pos] = 100 * (current / prior - 1)
            if pd.notna(values[pos]) and not isfinite(values[pos]):
                raise ValueError("Non-finite calculation")
    out[metric] = pd.array(values, dtype="Float64")
    units = {
        "change": unit,
        "moving_average": unit,
        "pp": "percentage points",
        "index": "base = 100",
    }
    out.attrs.update(
        columns=list(out),
        calculation={
            "metric": metric,
            "unit": units.get(metric, "%"),
            "base": base
            or ("first numeric period per group" if metric == "cagr" else None),
            "periods": periods if metric == "moving_average" else None,
            "missing": int(out[metric].isna().sum()),
        },
    )
    return out
