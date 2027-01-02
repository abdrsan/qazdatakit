import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any

from . import Atlas, DataError, Kazakhstan, __version__
from .analytics import METRICS
from .citation import FORMATS
from .output import export, read_csv_export, result
from .warehouse import VALUE_CHANGES


def _refresh_manifest(
    client: Kazakhstan, args: argparse.Namespace, ascii_json: bool
) -> dict[str, Any]:
    """Publish a complete private manifest without replacing a competing writer."""
    if args.manifest is None:
        return client.refresh(args.ids, force=args.force)
    target = Path(args.manifest)
    database = Path(args.warehouse).resolve()
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Manifest destination already exists: {target}")
    if os.path.basename(args.manifest) in ("", ".", ".."):
        raise ValueError("Manifest must name a file")
    # Protect sidecar names even on case-insensitive volumes.
    if (
        str(target.resolve()).casefold()
        in {
            (str(database) + suffix).casefold()
            for suffix in ("", "-wal", "-shm", "-journal")
        }
        or target.resolve() in database.parents
    ):
        raise ValueError("Manifest conflicts with SQLite archive or journal")
    if target.parent.resolve() == database.parent:
        database.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix=".qazdata-") as folder:
        with NamedTemporaryFile(
            dir=folder, mode="w", encoding="utf-8", delete=False
        ) as stream:
            staged = Path(stream.name)
        # Check filesystem support before any network or archive work.
        probe = Path(folder) / target.name
        try:
            os.link(staged, probe)
        except OSError as exc:
            raise OSError(f"Cannot stage manifest on this filesystem: {exc}") from exc
        probe.unlink()
        report = client.refresh(args.ids, force=args.force)
        try:
            with staged.open("w", encoding="utf-8") as output:
                json.dump(report, output, ensure_ascii=False, indent=2, allow_nan=False)
                output.flush()
                os.fsync(output.fileno())
            os.link(staged, target)
        except (OSError, ValueError) as exc:
            print(json.dumps(report, ensure_ascii=ascii_json))
            raise ValueError(
                f"Refresh completed but manifest was not saved: {exc}"
            ) from exc
        return report


def _pins(pairs: list[tuple[str, Any]]) -> dict[str, int]:
    if len(dict(pairs)) != len(pairs) or any(
        type(value) is not int for _, value in pairs
    ):
        raise ValueError("Expected a JSON object with unique IDs and integer versions")
    return dict(pairs)


def main() -> int:
    # Redirected Windows streams can use a legacy code page. JSON escapes
    # preserve all languages when a pipe cannot carry UTF-8 text.
    ascii_json = (getattr(sys.stdout, "encoding", None) or "utf-8").lower() not in (
        "utf-8",
        "utf8",
    )
    parser = argparse.ArgumentParser(
        description="Kazakhstan public data. JSON output except formatted citations."
    )
    parser.add_argument(
        "--version", action="version", version=f"QazDataKit {__version__}"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sources", help="list implemented datasets")
    search = commands.add_parser("search", help="search catalog")
    search.add_argument("query")
    search.add_argument("--include-discovered", action="store_true")
    search.add_argument("--category")
    for field in ("provider", "geography", "status", "year", "latest-since"):
        search.add_argument(
            "--" + field, type=int if field in ("year", "latest-since") else str
        )
    refresh = commands.add_parser(
        "refresh", help="Check due datasets and retain verified versions"
    )
    refresh.add_argument("warehouse")
    refresh.add_argument("ids", nargs="+")
    refresh.add_argument("--force", action="store_true")
    refresh.add_argument("--manifest", help="Write a new private JSON file")
    for name in ("cite", "status"):
        sub = commands.add_parser(name)
        sub.add_argument("dataset")
        sub.add_argument("--warehouse")
        sub.add_argument("--version", type=int)
        if name == "cite":
            sub.add_argument("--format", choices=FORMATS, default="text")
    sync = commands.add_parser("sync", help="Archive one or more default selections")
    sync.add_argument("warehouse")
    sync.add_argument("ids", nargs="+")
    sync.add_argument("--max-age", type=float, default=86400)
    sync.add_argument(
        "--quality",
        choices=["warn", "strict", "raw"],
        default="warn",
        help="warn annotates known publisher defects, strict refuses them, raw ignores the registry",
    )
    for name in ("history", "local"):
        sub = commands.add_parser(name)
        sub.add_argument("warehouse")
        sub.add_argument("dataset")
        if name == "local":
            sub.add_argument("--version", type=int)
            sub.add_argument("--output")
            sub.add_argument("--limit", type=int, default=100)
            sub.add_argument("--offset", type=int, default=0)
            sub.add_argument(
                "--quality",
                choices=["warn", "strict", "raw"],
                default="warn",
                help="warn annotates known publisher defects, strict refuses them, raw ignores the registry",
            )
    verify = commands.add_parser(
        "verify", help="Check stored archive versions without writing"
    )
    verify.add_argument("warehouse")
    verify.add_argument("dataset", nargs="?")
    upgrade = commands.add_parser(
        "upgrade", help="Re-digest legacy archive rows after v1 verification"
    )
    upgrade.add_argument("warehouse")
    upgrade.add_argument("dataset", nargs="?")
    labour = commands.add_parser(
        "labour-check",
        help="Compare archived BNS unemployment rates with counts offline",
    )
    labour.add_argument("warehouse")
    labour.add_argument("--versions", help="JSON object returned by sync")
    labour.add_argument("--tolerance-pp", type=float, default=0.15)
    revisions = commands.add_parser("revisions", help="Compare archived observations")
    revisions.add_argument("warehouse")
    revisions.add_argument("dataset")
    revisions.add_argument("before", type=int)
    revisions.add_argument("after", type=int)
    revisions.add_argument(
        "--value-change",
        choices=VALUE_CHANGES,
        help="Only changed rows with this value transition on shared keys",
    )
    revisions.add_argument("--limit", type=int, default=100)
    revisions.add_argument("--offset", type=int, default=0)
    change = commands.add_parser(
        "housing-change", help="Compare nominal city prices across two 2026 months"
    )
    change.add_argument("base")
    change.add_argument("end")
    change.add_argument("--output")
    panel = commands.add_parser("panel", help="Align national indicators by year")
    panel.add_argument("start", type=int)
    panel.add_argument("end", type=int)
    panel.add_argument("ids", nargs="+")
    panel.add_argument(
        "--regional",
        action="store_true",
        help="Align BNS labour by region or housing by city",
    )
    analysis = commands.add_parser(
        "analyze",
        help="Calculate a calendar metric on one series",
        description="Append a metric to annual or monthly observations. Missing reference periods stay null.",
        epilog="Examples: qazdata analyze population yoy | qazdata analyze inflation pp | qazdata analyze population index --base 2015",
    )
    analysis.add_argument("dataset")
    analysis.add_argument(
        "--start",
        type=int,
        help="First output year. Earlier observations still inform calculations.",
    )
    analysis.add_argument("--end", type=int, help="Last output year, inclusive")
    analysis.add_argument(
        "--latest",
        type=int,
        help="Keep the last N distinct periods in range, including missing values and all regions",
    )
    analysis.add_argument("metric", choices=METRICS)
    analysis.add_argument(
        "--base", help="YYYY or YYYY-MM. Required for index, optional for cagr."
    )
    analysis.add_argument(
        "--periods",
        type=int,
        default=3,
        help="Trailing moving_average window, 1 to 1200 (default 3)",
    )
    regions = commands.add_parser(
        "compare-regions", help="Rank BNS labour regions or housing cities by period"
    )
    regions.add_argument(
        "year", type=int, help="2001–2025 for labour or 2026 for housing"
    )
    regions.add_argument(
        "ids",
        nargs="+",
        help="2 to 12 BNS labour indicators or city housing indicators",
    )
    regions.add_argument(
        "--region",
        action="append",
        help="Repeat to rank only selected locations. Highest value ranks first.",
    )
    for op in (analysis, regions):
        op.add_argument("--offset", type=int, default=0)
        op.add_argument("--output")
    report_cmd = commands.add_parser("report", help="Create an annual WDI workbook")
    report_cmd.add_argument("kind", choices=["economy"])
    report_cmd.add_argument(
        "--start", type=int, default=2015, help="First year (default 2015)"
    )
    report_cmd.add_argument(
        "--end", type=int, help="Last year (default previous calendar year)"
    )
    report_cmd.add_argument(
        "--output",
        required=True,
        help="New .xlsx file. A .meta.json sidecar is created alongside it.",
    )
    for operation in (panel, change, analysis, regions, report_cmd):
        operation.add_argument(
            "--warehouse", help="Existing SQLite archive for offline replay"
        )
        operation.add_argument("--versions", help="JSON object returned by sync")
        operation.add_argument(
            "--quality",
            choices=["warn", "strict", "raw"],
            default="warn",
            help="warn annotates known publisher defects, strict refuses them, raw ignores the registry",
        )
    panel.add_argument("--offset", type=int, default=0)
    panel.add_argument("--snapshot", action="store_true")
    panel.add_argument("--output", help="New CSV, JSON, XLSX or Parquet file")
    commands.add_parser("info", help="describe dataset").add_argument("dataset")
    validation = commands.add_parser("validate", help="profile local CSV")
    validation.add_argument("path")
    validation.add_argument(
        "--require-metadata",
        action="store_true",
        help="Require matching dataset or panel .meta.json metadata (exit 2 if missing or invalid)",
    )
    validation.add_argument(
        "--require-continuous",
        action="store_true",
        help="Flag missing years or months between finite observations in regular series",
    )
    validation.add_argument(
        "--require-latest-groups",
        action="store_true",
        help="Flag each observed region or currency without a finite value in the latest selected period",
    )
    validation.add_argument(
        "--fail-on-issues",
        action="store_true",
        help="Print the report and exit 1 if any quality checks fail",
    )
    commands.add_parser("health", help="probe live contracts").add_argument(
        "dataset", nargs="?"
    )
    mcp = commands.add_parser("mcp", help="start MCP over stdio")
    mcp.add_argument("--warehouse", help="Allow read-only replay from this archive")
    mcp.add_argument(
        "--snapshots",
        action="store_true",
        help="Allow tools to read private .research publisher snapshots",
    )
    places = commands.add_parser("places", help="Offline KATO name or code prefix")
    places.add_argument("query")
    places.add_argument("--region")
    places.add_argument("--limit", type=int, default=50)
    places.add_argument("--offset", type=int, default=0)
    for action in ("district", "compare"):
        sub = commands.add_parser(action, help="Offline BNS regional atlas")
        if action == "district":
            sub.add_argument("code")
        sub.add_argument("start", type=int)
        sub.add_argument("end", type=int)
    for name in ("fetch", "export"):
        sub = commands.add_parser(name, help=f"{name} observations")
        sub.add_argument("dataset")
        sub.add_argument("--snapshot", action="store_true")
        sub.add_argument("--start", type=int, help="first year")
        sub.add_argument("--end", type=int, help="last year")
        sub.add_argument("--region", help="Region or city")
        sub.add_argument("--on", help="FX date YYYY-MM-DD")
        sub.add_argument("--currency")
        if name == "export":
            sub.add_argument(
                "--format", choices=["csv", "json", "xlsx", "parquet"], required=True
            )
        else:
            sub.add_argument("--limit", type=int, default=200)
            sub.add_argument("--offset", type=int, default=0)
        sub.add_argument(
            "--quality",
            choices=["warn", "strict", "raw"],
            default="warn",
            help="warn annotates known publisher defects, strict refuses them, raw ignores the registry",
        )
    for probe in (
        refresh,
        sync,
        commands.choices["health"],
        panel,
        analysis,
        regions,
        report_cmd,
        change,
        commands.choices["fetch"],
        commands.choices["export"],
    ):
        probe.add_argument(
            "--batch-budget", type=float, help="Total network budget in seconds"
        )
        probe.add_argument(
            "--request-budget", type=float, help="Seconds per URL including retries"
        )
    args = parser.parse_args()
    cmd = args.command
    budgets = {
        key: getattr(args, key)
        for key in ("request_budget", "batch_budget")
        if getattr(args, key, None) is not None
    }
    out: Any
    status = 0
    try:
        if cmd in ("cite", "status", "refresh"):
            with Kazakhstan(warehouse=args.warehouse, **budgets) as client:
                if cmd == "cite":
                    print(client.cite(args.dataset, args.version, format=args.format))
                    return 0
                if cmd == "refresh":
                    out = _refresh_manifest(client, args, ascii_json)
                    status = int(any(row["action"] == "failed" for row in out.values()))
                else:
                    out = client.status(args.dataset, args.version)
                print(json.dumps(out, ensure_ascii=ascii_json))
                return status
        if cmd in ("sync", "local", "history", "revisions", "upgrade", "verify"):
            with Kazakhstan(
                warehouse=args.warehouse,
                **budgets,
                quality=getattr(args, "quality", "warn"),
            ) as archive:
                if cmd == "verify":
                    out = archive.verify_archive(args.dataset)
                    status = int(out["counts"]["rejected"] > 0)
                elif cmd == "upgrade":
                    out = archive.upgrade(getattr(args, "dataset", None))
                elif cmd == "sync":
                    out = archive.sync(args.ids, max_age=args.max_age)
                elif cmd == "revisions":
                    out = archive.revisions(
                        args.dataset,
                        args.before,
                        args.after,
                        value_change=args.value_change,
                        limit=args.limit,
                        offset=args.offset,
                    )
                elif cmd == "history":
                    out = archive.history(args.dataset)
                else:
                    df = archive.local(args.dataset, args.version)
                    out = result(df, args.limit, args.offset)
                    if args.output:
                        export(df, args.output)
            print(json.dumps(out, ensure_ascii=ascii_json, default=str))
            return status
        if cmd == "mcp":
            from .mcp import enable_archive, enable_snapshots, server

            if args.warehouse is not None:
                enable_archive(args.warehouse)
            if args.snapshots:
                enable_snapshots()

            server.run(transport="stdio")
            return 0
        if cmd in ("places", "district", "compare"):
            atlas = Atlas()
            if cmd == "places":
                out = atlas.search(args.query, args.region, args.limit, args.offset)
            elif cmd == "district":
                out = atlas.district(args.code, args.start, args.end)
            else:
                out = atlas.compare(args.start, args.end)
            print(json.dumps(out, ensure_ascii=ascii_json))
            return 0
        options: dict[str, Any] = dict(budgets)
        versions = None
        if getattr(args, "snapshot", False):
            options["snapshot"] = True
        if getattr(args, "quality", "warn") != "warn":
            options["quality"] = args.quality
        if cmd in (
            "housing-change",
            "panel",
            "labour-check",
            "analyze",
            "compare-regions",
            "report",
        ):
            if cmd != "labour-check" and (args.warehouse is None) != (
                args.versions is None
            ):
                raise ValueError("Pass --warehouse and --versions together")
            if args.warehouse is not None:
                options["warehouse"] = args.warehouse
            if args.versions is not None:
                versions = json.loads(args.versions, object_pairs_hook=_pins)
                if not isinstance(versions, dict):
                    raise ValueError("Expected a JSON version map")
            if getattr(args, "offset", 0) < 0:
                raise ValueError("Expected offset >= 0")
        with Kazakhstan(**options) as kz:
            if cmd == "labour-check":
                out = kz.check_consistency(
                    versions=versions, tolerance_pp=args.tolerance_pp
                )
            elif cmd == "housing-change":
                df = kz.housing_change(args.base, args.end, versions=versions)
                if args.output:
                    export(df, args.output)
                out = result(df)
            elif cmd == "report":
                df = kz.economy_report(
                    args.start, args.end, output=args.output, versions=versions
                )
                out = {"file": args.output, "quality": kz.validate(df).model_dump()}
            elif cmd in ("analyze", "compare-regions"):
                if cmd == "analyze":
                    if versions is not None and (
                        set(versions) != {args.dataset}
                        or type(versions[args.dataset]) is not int
                    ):
                        raise ValueError("Pin the requested dataset")
                    df = kz.analyze(
                        args.dataset,
                        args.metric,
                        base=args.base,
                        start=args.start,
                        end=args.end,
                        latest=args.latest,
                        periods=args.periods,
                        version=versions[args.dataset] if versions else None,
                    )
                else:
                    df = kz.compare_regions(
                        args.ids, args.year, regions=args.region, versions=versions
                    )
                if args.output:
                    export(df, args.output)
                out = result(df, limit=500, offset=args.offset)
            elif cmd == "panel":
                df = kz.panel(
                    args.ids,
                    args.start,
                    args.end,
                    regional=args.regional,
                    versions=versions,
                )
                if args.output:
                    export(df, args.output)
                out = result(df, limit=500, offset=args.offset)
            elif cmd == "search":
                out = [
                    d.model_dump()
                    for d in kz.search(
                        args.query,
                        include_discovered=args.include_discovered,
                        category=args.category,
                        provider=args.provider,
                        geography=args.geography,
                        status=args.status,
                        year=args.year,
                        latest_since=args.latest_since,
                    )
                ]
            elif cmd == "sources":
                out = [d.model_dump() for d in kz.search(getattr(args, "query", ""))]
            elif cmd == "info":
                out = kz.describe(args.dataset).model_dump()
            elif cmd == "validate":
                frame = read_csv_export(
                    args.path, require_metadata=args.require_metadata
                )
                report = kz.validate(
                    frame,
                    require_latest_groups=args.require_latest_groups,
                    require_continuous=args.require_continuous,
                )
                out = report.model_dump()
                status = int(args.fail_on_issues and not report.ok)
                out["scope"] = (
                    "panel"
                    if "series" in frame.attrs
                    else frame.attrs.get("id", "generic")
                )
                out["quality_flags"] = frame.attrs.get("quality_flags", [])
            elif cmd == "health":
                out = [kz.health(args.dataset)] if args.dataset else kz.health_all()
                status = int(any(not item["available"] for item in out))
            else:
                df = kz.get(
                    args.dataset,
                    start=args.start,
                    end=args.end,
                    region=args.region,
                    on=args.on,
                    currency=args.currency,
                )
                if cmd == "fetch":
                    out = result(df, args.limit, args.offset)
                else:
                    path = f"{args.dataset}.{args.format}"
                    export(df, path)
                    out = {
                        "file": path,
                        "metadata": df.attrs,
                        "quality": kz.validate(df).model_dump(),
                    }
        print(json.dumps(out, ensure_ascii=ascii_json, default=str))
        return status
    except (DataError, ValueError, OSError, ImportError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
