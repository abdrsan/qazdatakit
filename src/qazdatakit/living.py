"""Local refresh policy. Polling intervals are not promises by publishers."""

from datetime import UTC, datetime
from typing import Any

import pandas as pd

from .catalog import DataError, Dataset
from .validation import validate

IDENTITY_FIELDS = ("unit", "source", "frequency", "indicator", "geography")
CAPTURE_FIELDS = (*IDENTITY_FIELDS, "url", "terms", "note", "title")


def definition_changed(
    d: Dataset, frame: pd.DataFrame, *, identity_only: bool = False
) -> bool:
    fields = IDENTITY_FIELDS if identity_only else CAPTURE_FIELDS
    return any(frame.attrs.get(field) != getattr(d, field) for field in fields)


def interval(d: Dataset) -> int:
    if d.source == "OWID Energy":
        return 90 * 86400
    return {"daily": 86400, "monthly": 7 * 86400}.get(d.frequency, 30 * 86400)


def recent_check(d: Dataset, checked: object) -> bool:
    """Only timezone-aware checks inside the polling window support CURRENT."""
    if not isinstance(checked, str):
        return False
    try:
        stamp = datetime.fromisoformat(checked)
    except ValueError:
        return False
    if stamp.tzinfo is None:
        return False
    return 0 <= (datetime.now(UTC) - stamp).total_seconds() <= interval(d)


def methodology(d: Dataset) -> str | None:
    return "OWID Energy frozen legacy" if d.source == "OWID Energy" else None


def validate_update(
    frame: pd.DataFrame, previous: pd.DataFrame | None, *, automatic: bool
) -> None:
    report = validate(frame)
    blockers = {
        "empty",
        "non_unique",
        "invalid_date",
        "non_finite",
        "invalid_number",
        "non_positive",
        "fractional",
        "out_of_bounds",
        "wrong_type.value",
        "missing.date",
        "missing.region",
        "missing.currency",
    }
    failed = sorted(blockers.intersection(report.issues))
    if failed or report.latest_value_period is None:
        raise DataError(
            "Rejected update: " + (", ".join(failed) or "no numeric observations")
        )
    if previous is None:
        return
    if set(frame) != set(previous) or any(
        previous.attrs.get(k) != frame.attrs.get(k)
        for k in ("source", "indicator", "frequency", "unit")
    ):
        raise DataError("Source schema or definition changed; review before updating")
    if automatic:
        columns = ["currency"] if "currency" in frame else ["date", "region"]
        if not set(previous[columns].itertuples(index=False, name=None)).issubset(
            frame[columns].itertuples(index=False, name=None)
        ):
            raise DataError(
                "Observation keys disappeared; review before replacing the series"
            )
    prior = validate(previous)
    if prior.latest and report.latest and report.latest < prior.latest:
        raise DataError("Latest period regressed")
    if (
        automatic
        and prior.latest_value_period
        and report.latest_value_period
        and report.latest_value_period < prior.latest_value_period
    ):
        raise DataError("Latest numeric observation regressed")
    if (
        frame.attrs.get("source_updated")
        and previous.attrs.get("source_updated")
        and frame.attrs["source_updated"] < previous.attrs["source_updated"]
    ):
        raise DataError("Publisher revision date regressed")


def manifest(
    d: Dataset,
    frame: pd.DataFrame | None = None,
    *,
    state: dict[str, Any] | None = None,
    newer: bool = False,
) -> dict[str, Any]:
    state = state or {}
    meta = frame.attrs if frame is not None else {}
    report = validate(frame) if frame is not None else None
    warnings = list(report.issues) if report else []
    warnings.extend(f["id"] for f in meta.get("quality_flags", []))
    if meta.get("integrity"):
        warnings.append(meta["integrity"])
    changed = frame is not None and definition_changed(d, frame)
    if changed:
        warnings.append("catalog_definition_changed")
        d = d.model_copy(
            update={field: meta[field] for field in CAPTURE_FIELDS if field in meta}
        )
    frozen = d.source == "OWID Energy"
    checked = state.get("checked")
    status = "UNKNOWN"
    if state.get("failure"):
        status = (
            "SOURCE_UNAVAILABLE" if state["failure"] == "fetch_failed" else "UNKNOWN"
        )
        warnings.append(state["failure"])
    elif newer:
        status = "UPDATE_AVAILABLE"
    elif frozen:
        status = "HISTORICAL"
    elif not changed and report and report.latest_value_period:
        if report.stale or report.issues.get("stale_groups"):
            status = "STALE"
        elif (
            recent_check(d, checked)
            and report.stale is False
            and not {
                "latest_without_value",
                "future_period",
                "groups_without_values",
            }.intersection(report.issues)
        ):
            status = "CURRENT"
    if frozen:
        warnings.append("Frozen legacy compilation. No new observations expected.")
    return {
        "dataset_id": d.id,
        "title": meta.get("title", d.title),
        "source": meta.get("source", d.source),
        "source_url": meta.get("url", d.url),
        "source_updated_at": meta.get("source_updated"),
        "last_checked_at": checked,
        "last_successful_fetch_at": state.get("fetched") or meta.get("retrieved_at"),
        "retrieved_at": meta.get("retrieved_at"),
        "latest_observation_period": report.latest_value_period if report else None,
        "first_observation_period": str(frame.loc[frame.value.notna(), "date"].min())
        if frame is not None and frame.value.notna().any()
        else None,
        "expected_update_frequency": "frozen" if frozen else d.frequency,
        "next_expected_update": None,
        "check_interval_seconds": interval(d),
        "freshness_status": status,
        "latest_period_stale": report.stale if report else None,
        "stale_groups": {
            name: detail.latest_value_period
            for name, detail in report.freshness.items()
            if detail.stale is True
        }
        if report
        else {},
        "dataset_version": meta.get("version"),
        "checksum": meta.get("digest"),
        "checksum_format": meta.get("digest_format"),
        "license": meta.get("terms")
        or d.terms
        or {
            "UN Data": "https://data.un.org/Host.aspx?Content=UNdataUse",
            "National Bank of Kazakhstan": "https://nationalbank.kz/ru/page/data-usage-terms",
        }.get(d.source),
        "methodology_version": meta.get("release") or methodology(d),
        "quality_warnings": warnings,
        "unit": meta.get("unit", d.unit),
        "geography": d.geography,
        "limitations": d.note,
        "credits": meta.get("credits"),
        "indicator": d.indicator,
    }
