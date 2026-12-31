"""Compare private WDI pages to local archive versions without network requests."""

import argparse
import json
import sqlite3

from qazdatakit import DataError, Kazakhstan
from qazdatakit.warehouse import VALUE_CHANGES, compare_records


def _compare(dataset, first, second):
    def records(frame):
        return frame.astype(object).where(frame.notna(), None).to_dict("records")

    for field in ("indicator", "country_iso3", "source", "unit"):
        if first.attrs[field] != second.attrs[field]:
            raise ValueError(f"Different {field} across captures")
    delta = compare_records(
        records(first),
        records(second),
        dimension="region",
        limit=max(500, len(first)),
        offset=0,
        overlap_only=True,
    )
    shared = delta["shared_keys"]
    coverage = "none"
    if shared:
        coverage = "partial"
        if (
            shared == len(first) == len(second)
            and first.attrs["full_history"]
            and second.attrs["full_history"]
        ):
            coverage = "full"
    left = first.dtypes.astype(str).to_dict()
    right = second.dtypes.astype(str).to_dict()
    return {
        "id": dataset,
        "coverage": coverage,
        "snapshot_only": len(first) - shared,
        "archive_only": len(second) - shared,
        "type_changes": {
            col: {"snapshot": left.get(col), "archive": right.get(col)}
            for col in sorted(left.keys() | right.keys())
            if left.get(col) != right.get(col)
        },
        "release_changed": first.attrs["source_updated"]
        != second.attrs["source_updated"],
        "snapshot": {
            k: first.attrs[k]
            for k in (
                "snapshot_sha256",
                "source_updated",
                "observed_range",
                "full_history",
            )
        },
        "archive": {
            k: second.attrs[k]
            for k in (
                "version",
                "digest",
                "digest_format",
                "source_updated",
                "observed_range",
                "full_history",
            )
        },
        **delta,
    }


def compare(path, dataset, version):
    with Kazakhstan(snapshot=True) as saved, Kazakhstan(warehouse=path) as archive:
        return _compare(dataset, saved.get(dataset), archive.local(dataset, version))


def review_all(path):
    """Review each integrated WDI series and record the selected version, without raw rows."""
    datasets = {}
    value_counts = dict.fromkeys(VALUE_CHANGES, 0)
    counts = {
        "compared": 0,
        "unavailable": 0,
        "full": 0,
        "partial": 0,
        "none": 0,
        "type_changes": 0,
        "release_changes": 0,
        "value_changes": 0,
    }
    with Kazakhstan(snapshot=True) as saved, Kazakhstan(warehouse=path) as archive:
        for d in archive.sources():
            if d.source != "World Bank WDI":
                continue
            history = archive.history(d.id)
            if not history:
                datasets[d.id] = {"status": "archive_unavailable"}
                continue
            version = history[0]["version"]
            stage = "archive_invalid"
            try:
                archived = archive.local(d.id, version)
                stage = "snapshot_unavailable"
                snapshot = saved.get(d.id)
                stage = "incompatible"
                result = _compare(d.id, snapshot, archived)
            except (DataError, ValueError, TypeError, KeyError, OSError) as exc:
                datasets[d.id] = {
                    "status": stage,
                    "version": version,
                    "error_type": type(exc).__name__,
                }
                continue
            changes = result.pop("rows")
            result["changed_periods"] = [row["date"] for row in changes]
            result["status"] = "reviewed"
            datasets[d.id] = result
            for kind, count in result["value_change_counts"].items():
                value_counts[kind] += count
            counts["compared"] += 1
            counts[result["coverage"]] += 1
            counts["type_changes"] += bool(result["type_changes"])
            counts["release_changes"] += result["release_changed"]
            counts["value_changes"] += any(
                "value" in row["changed_fields"] for row in changes
            )
    counts["unavailable"] = len(datasets) - counts["compared"]
    return {"counts": counts, "value_change_counts": value_counts, "datasets": datasets}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("warehouse")
    parser.add_argument("dataset", nargs="?")
    parser.add_argument("version", type=int, nargs="?")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Review the latest stored version of each WDI dataset",
    )
    args = parser.parse_args()
    if args.all and args.dataset is not None:
        parser.error("--all does not take a dataset or version")
    if not args.all and args.version is None:
        parser.error("pass a dataset and version or --all")
    try:
        report = (
            review_all(args.warehouse)
            if args.all
            else compare(args.warehouse, args.dataset, args.version)
        )
    except (DataError, ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))
