"""Known-issue registry and cross-dataset consistency checks.

Publisher values are never modified. ``apply_flags`` annotates frames with
registry entries that still match the returned data (``warn``), refuses to
return flagged data (``strict``) or passes publisher data untouched
(``raw``).
"""

import json
import math
from functools import lru_cache
from importlib.resources import files
from typing import Any

import pandas as pd

from .catalog import DataError

MODES = ("warn", "strict", "raw")


@lru_cache(maxsize=1)
def registry() -> dict[str, Any]:
    return json.loads(
        files(__package__).joinpath("known_issues.json").read_text(encoding="utf-8")
    )


def issues_for(dataset_id: str) -> list[dict[str, Any]]:
    """Registry entries that still describe the publisher's current output."""
    return [e for e in registry()["entries"] if e["dataset"] == dataset_id]


def _match(frame: pd.DataFrame, issue: dict[str, Any]) -> list[int]:
    """Row positions whose recorded fields still equal the defective publisher value."""
    if "date" not in frame or "value" not in frame:
        return []
    mask = frame.date.astype(str) == str(issue["date"])
    if "region" in frame and issue.get("region") is not None:
        mask &= frame["region"] == issue["region"]
    if "currency" in frame and issue.get("currency") is not None:
        mask &= frame.currency == issue["currency"]
    expected = issue.get("publisher_value")
    if expected is not None:
        values = pd.to_numeric(frame.value, errors="coerce")
        mask &= (values - float(expected)).abs() < 1e-9
    return [i for i, matched in enumerate(mask.fillna(False)) if matched]


def apply_flags(frame: pd.DataFrame, mode: str) -> pd.DataFrame:
    """Attach known-issue flags to ``frame.attrs`` or raise in strict mode.

    warn  — returned rows keep publisher values; ``attrs["quality_flags"]``
            lists each matched registry entry with row positions.
    strict — raise DataError when any flagged observation is returned.
    raw   — return the frame exactly as the publisher/archive produced it.
    """
    if mode not in MODES:
        raise ValueError("Expected quality mode warn, strict or raw")
    frame.attrs.pop("quality_flags", None)
    if mode == "raw":
        return frame
    ds = frame.attrs.get("id")
    if not ds:
        return frame
    flags = []
    for issue in issues_for(ds):
        rows = _match(frame, issue)
        if rows:
            flags.append({**issue, "rows": rows, "still_present": True})
    if flags:
        frame.attrs["quality_flags"] = flags
        if mode == "strict":
            refs = [
                f"{f['id']} {f['dataset']} {f['date']} {f.get('region') or ''}"
                for f in flags
            ]
            raise DataError(
                "Known publisher data defects in this selection: " + "; ".join(refs)
            )
    return frame


def apply_panel_flags(panel: pd.DataFrame, mode: str) -> pd.DataFrame:
    """Evaluate only aligned observations, with positions in the returned panel."""
    panel.attrs.pop("quality_flags", None)
    combined = []
    for key, meta in panel.attrs["series"].items():
        meta.pop("quality_flags", None)
        if (
            mode == "raw"
            or key not in panel
            or "date" not in panel
            or not issues_for(key)
        ):
            continue
        series = pd.DataFrame(
            {
                "date": panel.date,
                "region": panel.get("region", "Kazakhstan"),
                "value": panel[key],
            }
        )
        series.attrs["id"] = key
        flags = apply_flags(series, mode).attrs.get("quality_flags", [])
        if flags:
            meta["quality_flags"] = flags
            combined.extend(flags)
    if combined:
        panel.attrs["quality_flags"] = combined
    return panel


def refresh_flags(frame: pd.DataFrame) -> pd.DataFrame:
    """Reindex inherited pandas annotations without opting raw frames into warn."""
    if not frame.attrs.get("quality_flags"):
        return frame
    current = frame.copy(deep=False)
    if "series" in current.attrs:
        return apply_panel_flags(current, "warn")
    return apply_flags(current, "warn")


def labour_consistency(
    unemployed: pd.DataFrame,
    force: pd.DataFrame,
    rate: pd.DataFrame,
    *,
    tolerance_pp: float = 0.15,
) -> list[dict[str, Any]]:
    """Compare BNS unemployment rates against unemployed/labour-force ratios.

    Returns mismatches above ``tolerance_pp`` percentage points. Both counts must use
    the same scale. BNS labour workbooks report thousands of people.
    """
    return labour_report(unemployed, force, rate, tolerance_pp=tolerance_pp)[
        "mismatches"
    ]


def validate_tolerance(tolerance_pp: float) -> None:
    if not math.isfinite(tolerance_pp) or tolerance_pp < 0:
        raise ValueError("Expected a finite nonnegative tolerance")


def labour_report(
    unemployed: pd.DataFrame,
    force: pd.DataFrame,
    rate: pd.DataFrame,
    *,
    tolerance_pp: float = 0.15,
) -> dict[str, Any]:
    """Count coverage over the union of regional periods across all inputs."""
    validate_tolerance(tolerance_pp)
    keys = ["date", "region"]
    for frame in (unemployed, force, rate):
        if frame[keys].isna().any().any() or frame.duplicated(keys).any():
            raise DataError("Missing or duplicate labour comparison key")
    inputs = {
        "labor.regional_unemployment": rate,
        "labor.unemployed": unemployed,
        "labor.regional_force": force,
    }
    # Preserve the distinction between an absent key and an explicit null.
    indexed = {
        name: {
            (day, area): value
            for day, area, value in frame[[*keys, "value"]].itertuples(
                index=False, name=None
            )
        }
        for name, frame in inputs.items()
    }
    pairs = set().union(*(values.keys() for values in indexed.values()))
    skipped_details = []
    mismatches: list[dict[str, Any]] = []
    for pair in sorted(pairs, key=lambda key: (str(key[0]), str(key[1]))):
        reasons = {}
        numbers = {}
        for name, values in indexed.items():
            if pair not in values:
                reasons[name] = "missing_row"
                continue
            raw = values[pair]
            if not pd.api.types.is_scalar(raw) or isinstance(raw, complex):
                reasons[name] = "invalid_number"
                continue
            if pd.isna(raw):
                reasons[name] = "missing_value"
                continue
            number = pd.to_numeric(raw, errors="coerce")
            if pd.api.types.is_bool(raw) or pd.isna(number):
                reasons[name] = "invalid_number"
            elif not math.isfinite(number):
                reasons[name] = "non_finite"
            elif name == "labor.regional_force" and number <= 0:
                reasons[name] = "non_positive"
            else:
                numbers[name] = float(number)
        if reasons:
            skipped_details.append(
                {"date": str(pair[0]), "region": str(pair[1]), "reasons": reasons}
            )
            continue
        published = numbers["labor.regional_unemployment"]
        derived = numbers["labor.unemployed"] / numbers["labor.regional_force"] * 100
        delta = abs(published - derived)
        if not math.isfinite(delta):
            raise DataError("Non-finite labour comparison result")
        # Allow for binary rounding when subtracting rates at the cutoff.
        if delta > tolerance_pp + 1e-12:
            mismatches.append(
                {
                    "rule": "rate = unemployed / labour_force * 100",
                    "date": str(pair[0]),
                    "region": str(pair[1]),
                    "published": published,
                    "derived": round(derived, 4),
                    "delta_pp": round(delta, 4),
                }
            )
    mismatches.sort(key=lambda item: item["delta_pp"], reverse=True)
    return {
        "compared": len(pairs) - len(skipped_details),
        "skipped": len(skipped_details),
        "skipped_details": skipped_details,
        "mismatches": mismatches,
    }
