from datetime import date
from itertools import pairwise
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field

from .connectors.regional import CITIES
from .normalization import region
from .quality import refresh_flags


class PeriodGap(BaseModel):
    group: str | None
    after: str
    before: str
    missing: int


def _period_gaps(
    dates: dict[str | None, set[tuple[date, str]]], frequency: str | None
) -> list[PeriodGap]:
    """Describe gaps between finite observations without expanding the calendar."""
    if frequency is None:
        widths = {len(label) for series in dates.values() for _, label in series}
        if widths == {4}:
            frequency = "annual"
        elif widths == {7}:
            frequency = "monthly"
    if frequency not in ("annual", "monthly"):
        return []
    gaps = []
    for group in sorted(dates, key=str):
        for (start, after), (end, before) in pairwise(sorted(dates[group])):
            distance = end.year - start.year
            if frequency == "monthly":
                distance = distance * 12 + end.month - start.month
            if distance > 1:
                gaps.append(
                    PeriodGap(
                        group=group, after=after, before=before, missing=distance - 1
                    )
                )
    return gaps


class Freshness(BaseModel):
    latest: str | None
    latest_value_period: str | None
    stale: bool | None


class SeriesFreshness(Freshness):
    period_gaps: list[PeriodGap] = Field(default_factory=list)
    missing_latest_groups: list[str] = Field(default_factory=list)
    regions: dict[str, Freshness] = Field(default_factory=dict)


class Report(BaseModel):
    rows: int
    issues: dict[str, int]
    latest: str | None
    stale: bool | None
    ok: bool
    latest_value_period: str | None = None
    period_gaps: list[PeriodGap] = Field(default_factory=list)
    missing_latest_groups: list[str] = Field(default_factory=list)
    series_freshness: dict[str, SeriesFreshness] = Field(default_factory=dict)
    freshness: dict[str, Freshness] = Field(default_factory=dict)


def validate(
    df: pd.DataFrame,
    *,
    required: tuple[str, ...] = (),
    unique: tuple[str, ...] = (),
    max_age_days: int | None = None,
    require_latest_groups: bool = False,
    require_continuous: bool = False,
    max_change: float | None = None,
    today: date | None = None,
) -> Report:
    issues: dict[str, int] = {}

    def add(key: str, n: Any) -> None:
        if n:
            issues[key] = int(n)

    meta = refresh_flags(df).attrs
    ds = meta.get("id")
    today = today or date.today()
    add("empty", df.empty)
    add("quality_flags", len(meta.get("quality_flags") or ()))
    add("duplicates", df.duplicated().sum())
    for col in df:
        if col == "kato_current" and col not in required:
            continue  # Country totals, city price rows and historical regions lack current codes.
        add(f"missing.{col}", df[col].isna().sum())
    for col in set(required) | set(meta.get("columns", [])) | set(unique):
        add(f"missing_column.{col}", col not in df)
    if meta.get("columns"):
        add("schema_changed", list(df) != meta["columns"])
    series_freshness: dict[str, SeriesFreshness] = {}
    series = meta.get("series") or {}
    if series:
        dimensions = ["date", "region"] if meta.get("geography") else ["date"]
        for name in [*dimensions, *series]:
            add(f"missing_column.{name}", name not in df)
        for name, info in series.items():
            if name not in df:
                continue
            column = pd.DataFrame({"value": df[name]})
            for dimension in dimensions:
                if dimension in df:
                    column[dimension] = df[dimension]
            # Panels have explicit time ranges, even when pinned source frames do not.
            column.attrs.update(
                id=name,
                unit=info.get("unit"),
                frequency=info.get("frequency") or meta.get("frequency"),
                historical_selection=True,
            )
            assessment = validate(
                column,
                today=today,
                max_age_days=max_age_days,
                require_latest_groups=require_latest_groups,
                require_continuous=require_continuous,
            )
            series_freshness[name] = SeriesFreshness(
                regions=assessment.freshness,
                period_gaps=assessment.period_gaps,
                missing_latest_groups=assessment.missing_latest_groups,
                latest=assessment.latest,
                latest_value_period=assessment.latest_value_period,
                stale=assessment.stale,
            )
            for issue, count in assessment.issues.items():
                if issue in {
                    "missing_periods",
                    "missing_latest_groups",
                    "stale_groups",
                    "groups_without_values",
                    "stale_period",
                    "latest_without_value",
                    "non_positive",
                    "fractional",
                    "invalid_number",
                    "non_finite",
                    "out_of_bounds",
                    "wrong_type.value",
                }:
                    add(f"{issue}.{name}", count)
        if set(dimensions) <= set(df):
            add("non_unique", df.duplicated(dimensions).sum())
    keys = list(unique) or (
        ["date", "currency" if ds == "exchange_rates" else "region"] if ds else []
    )
    if keys and set(keys) <= set(df):
        add("non_unique", df.duplicated(keys).sum())
    if "region" in df and meta.get("geography") == "Kazakhstan and cities":
        add(
            "unknown_region",
            (
                ~df.region.dropna().isin(
                    [*CITIES, "Kazakhstan", "Astana", "Almaty", "Shymkent"]
                )
            ).sum(),
        )
    elif "region" in df:
        add("unknown_region", sum(region(str(v)) is None for v in df.region.dropna()))
    finite = None
    if "value" in df:
        # pandas treats booleans as numbers, including in mixed object columns.
        raw = df.value
        if pd.api.types.is_bool_dtype(raw.dtype):
            values = pd.Series(float("nan"), index=raw.index)
        else:
            if not pd.api.types.is_numeric_dtype(raw.dtype):
                raw = raw.mask(raw.astype(object).map(pd.api.types.is_bool))
            values = pd.to_numeric(raw, errors="coerce")
        add("invalid_number", (values.isna() & df.value.notna()).sum())
        infinite = values.isin([float("inf"), -float("inf")])
        finite = (values.notna() & ~infinite).tolist()
        add("non_finite", infinite.sum())
        if ds in (
            "population",
            "regional_population",
            "population_recast",
            "exchange_rates",
        ):
            add("non_positive", (values <= 0).sum())
        if ds in ("population", "regional_population", "population_recast"):
            add("fractional", (values % 1 != 0).where(values.notna(), False).sum())
        if ds and not pd.api.types.is_numeric_dtype(df.value):
            add("wrong_type.value", 1)
        if meta.get("unit") == "%":
            add("out_of_bounds", ((values < 0) | (values > 100)).sum())
        if max_change is not None and "date" in df:
            dim = (
                "currency" if "currency" in df else "region" if "region" in df else None
            )
            ordered = df.assign(_v=values).sort_values("date", kind="stable")
            grouped = ordered.groupby(dim if dim else lambda _: 0)["_v"]
            add(
                "change_exceeded",
                int((grouped.diff().abs() / grouped.shift().abs() > max_change).sum()),
            )
    freshness: dict[str, Freshness] = {}
    periods: dict[str, tuple[date, str]] = {}
    numeric_dates: dict[str | None, set[tuple[date, str]]] = {}
    observations: dict[str, tuple[date, str]] = {}
    groups: list[str | None] = []
    if finite is not None and "date" in df:
        for dimension in ("currency", "region"):
            if dimension in df:
                groups = [None if pd.isna(v) else str(v) for v in df[dimension]]
                break
    latest = None
    stale = None
    observed: tuple[date, str] | None = None
    if "date" in df:
        frequency = meta.get("frequency")
        annual = frequency in ("annual", "annual benchmarks")
        check_gaps = frequency in (None, "annual", "monthly")
        labels = df.date
        valid = []
        for i, raw in enumerate(labels):
            label = str(raw)
            try:
                if (
                    len(label) == 4
                    and label.isascii()
                    and label.isdecimal()
                    and (annual or not ds)
                ):
                    day = (
                        date(int(label), 1, 1)
                        if ds == "population_recast"
                        else date(int(label), 12, 31)
                    )
                elif (
                    (meta.get("frequency") == "monthly" or not ds)
                    and not annual
                    and len(label) == 7
                ):
                    day = date.fromisoformat(label + "-01")
                    if day.isoformat()[:7] != label:
                        raise ValueError
                elif not annual and len(label) == 10:
                    day = date.fromisoformat(label)
                    if day.isoformat() != label:
                        raise ValueError
                else:
                    raise ValueError
                period = (day, label)
                valid.append(period)
                group = groups[i] if groups else None
                if group is not None:
                    periods[group] = max(periods.get(group, period), period)
                if finite is not None and finite[i]:
                    if group is not None:
                        observations[group] = max(
                            observations.get(group, period), period
                        )
                    if check_gaps and (not groups or group is not None):
                        numeric_dates.setdefault(group, set()).add(period)
                    if observed is None or day > observed[0]:
                        observed = period
            except ValueError:
                pass
        add("invalid_date", df.date.count() - len(valid))
        if valid:
            last, latest = max(valid)
            add("future_period", sum(d > today for d, _ in valid))
            if max_age_days is None and ds and not meta.get("historical_selection"):
                max_age_days = (
                    730 if annual else 92 if meta.get("frequency") == "monthly" else 7
                )
            if finite is not None and (observed is None or observed[0] < last):
                add("latest_without_value", 1)
            if observed is not None:
                last = observed[0]
            if max_age_days is not None and (finite is None or observed is not None):
                stale = (today - last).days > max_age_days
                add("stale_period", stale)
    for group in sorted({g for g in groups if g is not None}):
        newest = periods.get(group)
        observation = observations.get(group)
        freshness[group] = Freshness(
            latest=newest[1] if newest else None,
            latest_value_period=observation[1] if observation else None,
            stale=(today - observation[0]).days > max_age_days
            if observation and max_age_days is not None
            else None,
        )
    # Compare only groups present in this selection. Coverage is distinct from age.
    missing_latest_groups = [
        group
        for group, item in freshness.items()
        if latest is not None and item.latest_value_period != latest
    ]
    if require_latest_groups:
        add("missing_latest_groups", len(missing_latest_groups))
    add("stale_groups", sum(item.stale is True for item in freshness.values()))
    add("groups_without_values", len(periods) - len(observations))
    gaps = _period_gaps(numeric_dates, meta.get("frequency"))
    if require_continuous:
        add("missing_periods", sum(gap.missing for gap in gaps))
    return Report(
        period_gaps=gaps,
        freshness=freshness,
        missing_latest_groups=missing_latest_groups,
        series_freshness=series_freshness,
        rows=len(df),
        issues=issues,
        latest=latest,
        stale=stale,
        ok=not issues,
        latest_value_period=observed[1] if observed else None,
    )
