import json
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _dist_version
from pathlib import Path
from typing import Any, Literal, TypeVar

from mcp.server.fastmcp import FastMCP
from pydantic import StrictBool, StrictFloat, StrictInt

from .atlas import Atlas
from .client import Kazakhstan
from .output import result, result_summary
from .warehouse import ValueChange

server = FastMCP("QazDataKit")
try:
    server._mcp_server.version = _dist_version(
        "qazdatakit"
    )  # FastMCP has no version param
except PackageNotFoundError:
    pass
_archive: Path | None = None
_snapshots = False
_MAX_RESPONSE_BYTES = 1_000_000
T = TypeVar("T")


def _bounded(payload: T) -> T:
    """Reject a tool response that would overwhelm a stdio client."""
    size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    if size > _MAX_RESPONSE_BYTES:
        raise ValueError(
            "MCP response exceeds 1 MB; narrow the selection or request a smaller page"
        )
    return payload


def _archive_path() -> Path:
    if _archive is None:
        raise ValueError(
            "Archive replay requires the server startup option --warehouse"
        )
    return _archive


def enable_snapshots() -> None:
    """Opt-in: let tools read private .research publisher snapshots."""
    global _snapshots
    _snapshots = True


def _snapshot_ok(snapshot: bool) -> None:
    if snapshot and not _snapshots:
        raise ValueError(
            "Snapshot mode reads private local files and requires the server startup option --snapshots"
        )


def _quality_mode(quality: str) -> str:
    if quality not in ("warn", "strict", "raw"):
        raise ValueError("Expected quality mode warn, strict or raw")
    return quality


def enable_archive(path: str) -> None:
    """Only the host selects the archive. Never accept paths or writes from tools."""
    global _archive
    target = Path(path).resolve()
    if not target.is_file() or _archive is not None:
        raise ValueError("Choose one existing archive at startup")
    _archive = target

    @server.tool()
    def archive_verify(dataset_id: str | None = None) -> dict[str, Any]:
        """Check saved digests in the host archive, optionally for one dataset. No writes."""
        with Kazakhstan(warehouse=_archive_path()) as kz:
            return _bounded(kz.verify_archive(dataset_id))

    @server.tool()
    def archive_labour_check(
        versions: dict[str, StrictInt] | None = None,
        tolerance_pp: StrictFloat = 0.15,
    ) -> dict[str, Any]:
        """Compare archived BNS unemployment rates with counts. No refresh."""
        with Kazakhstan(warehouse=_archive_path()) as kz:
            return _bounded(
                kz.check_consistency(versions=versions, tolerance_pp=tolerance_pp)
            )

    @server.tool()
    def archive_history(
        dataset_id: str, limit: StrictInt = 100, offset: StrictInt = 0
    ) -> list[dict[str, Any]]:
        """List stored versions, newest first. No refresh."""
        if not 1 <= limit <= 500 or offset < 0:
            raise ValueError("Expected limit 1..500 and offset >= 0")
        with Kazakhstan(warehouse=_archive_path()) as kz:
            return _bounded(kz.history(dataset_id)[offset : offset + limit])

    @server.tool()
    def archive_dataset(
        dataset_id: str,
        version: StrictInt,
        limit: StrictInt = 100,
        offset: StrictInt = 0,
    ) -> dict[str, Any]:
        """Read one pinned default selection from the host archive."""
        with Kazakhstan(warehouse=_archive_path()) as kz:
            return _bounded(result(kz.local(dataset_id, version), limit, offset))

    @server.tool()
    def archive_revisions(
        dataset_id: str,
        before: StrictInt,
        after: StrictInt,
        limit: StrictInt = 100,
        offset: StrictInt = 0,
        value_change: ValueChange | None = None,
    ) -> dict[str, Any]:
        """Compare stored versions. A value_change filter selects changed rows on shared keys."""
        with Kazakhstan(warehouse=_archive_path()) as kz:
            return _bounded(
                kz.revisions(
                    dataset_id,
                    before,
                    after,
                    limit=limit,
                    offset=offset,
                    value_change=value_change,
                )
            )


@server.tool()
def dataset_status(
    dataset_id: str, archived: StrictBool = False, version: StrictInt | None = None
) -> dict[str, Any]:
    """Offline freshness, provenance, limitations and quality. Archive requires host opt-in."""
    with Kazakhstan(
        warehouse=_archive_path() if archived or version is not None else None
    ) as client:
        return _bounded(client.status(dataset_id, version))


@server.tool()
def cite_dataset(
    dataset_id: str,
    format: Literal["text", "apa", "bibtex", "json", "csl-json"] = "text",
    archived: StrictBool = False,
    version: StrictInt | None = None,
) -> str:
    """Cite metadata only unless a local capture is selected."""
    with Kazakhstan(
        warehouse=_archive_path() if archived or version is not None else None
    ) as client:
        return _bounded(client.cite(dataset_id, version, format=format))


@server.tool()
def search_datasets(
    query: str,
    include_discovered: bool = False,
    category: str | None = None,
    provider: str | None = None,
    geography: str | None = None,
    status: str | None = None,
    year: StrictInt | None = None,
    latest_since: StrictInt | None = None,
    limit: StrictInt = 25,
    offset: StrictInt = 0,
) -> list[dict[str, Any]]:
    """Catalog page. Year spans may contain gaps. latest_since tests last numeric year."""
    if any(v and len(v) > 256 for v in (query, category, provider, geography, status)):
        raise ValueError("Catalog filters must be at most 256 characters")
    if not 1 <= limit <= 50 or offset < 0:
        raise ValueError("Expected limit 1..50 and offset >= 0")
    return _bounded(
        [
            d.model_dump()
            for d in Kazakhstan.search(
                query,
                include_discovered=include_discovered,
                category=category,
                provider=provider,
                geography=geography,
                status=status,
                year=year,
                latest_since=latest_since,
            )[offset : offset + limit]
        ]
    )


@server.tool()
def list_sources(limit: StrictInt = 25, offset: StrictInt = 0) -> list[dict[str, Any]]:
    """List supported datasets and publishers."""
    return search_datasets("", limit=limit, offset=offset)


@server.tool()
def get_dataset_metadata(dataset_id: str) -> dict[str, Any]:
    """Return definitions, units and caveats."""
    return _bounded(Kazakhstan.describe(dataset_id).model_dump())


@server.tool()
def get_dataset(
    dataset_id: str,
    start: StrictInt | None = None,
    end: StrictInt | None = None,
    region: str | None = None,
    on: str | None = None,
    currency: str | None = None,
    limit: StrictInt = 100,
    offset: StrictInt = 0,
    snapshot: bool = False,
    quality: str = "warn",
) -> dict[str, Any]:
    """Data by inclusive year or exchange rates on YYYY-MM-DD. Limit 1..500."""
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError("Expected limit 1..500 and offset >= 0")
    _snapshot_ok(snapshot)
    with Kazakhstan(retries=1, snapshot=snapshot, quality=_quality_mode(quality)) as kz:
        return _bounded(
            result(
                kz.get(
                    dataset_id,
                    start=start,
                    end=end,
                    region=region,
                    on=on,
                    currency=currency,
                ),
                limit,
                offset,
            )
        )


@server.tool()
def get_population(
    start: StrictInt | None = None, end: StrictInt | None = None
) -> dict[str, Any]:
    """World Bank national population."""
    return get_dataset("population", start, end)


@server.tool()
def get_inflation(
    start: StrictInt | None = None, end: StrictInt | None = None
) -> dict[str, Any]:
    """World Bank annual CPI change in percent."""
    return get_dataset("inflation", start, end)


@server.tool()
def get_exchange_rates(
    on: str | None = None, currency: str | None = None
) -> dict[str, Any]:
    """Official KZT quotes per unit. Optional date YYYY-MM-DD."""
    return get_dataset("exchange_rates", on=on, currency=currency)


@server.tool()
def get_regional_statistics(
    region: str, start: StrictInt | None = None, end: StrictInt | None = None
) -> dict[str, Any]:
    """BNS population totals by named region or city."""
    return get_dataset("regional_population", start, end, region)


@server.tool()
def validate_dataset(dataset_id: str) -> dict[str, Any]:
    """Check an entire catalog dataset, without reading local files."""
    with Kazakhstan(retries=1) as kz:
        return _bounded(result_summary(kz.get(dataset_id)))


@server.tool()
def check_source_status(dataset_id: str) -> dict[str, Any]:
    """Probe a catalog endpoint and check its contract."""
    with Kazakhstan(retries=0) as kz:
        return _bounded(kz.health(dataset_id))


@server.tool()
def search_kato(
    query: str, region: str | None = None, limit: StrictInt = 50, offset: StrictInt = 0
) -> dict[str, Any]:
    """Local KATO edition. Search bilingual names or code prefix without resolving ties."""
    _snapshot_ok(True)
    return _bounded(Atlas().search(query, region, limit, offset))


@server.tool()
def district_population(
    code: str, start: StrictInt = 2009, end: StrictInt = 2026
) -> dict[str, Any]:
    """Local BNS Jan 1 population, sex and settlement breakdown for exact KATO."""
    _snapshot_ok(True)
    return _bounded(Atlas().district(code, start, end))


@server.tool()
def compare_regions(start: StrictInt, end: StrictInt) -> dict[str, Any]:
    """Local BNS salary and population comparison with national WDI CPI, 2010–2025."""
    _snapshot_ok(True)
    return _bounded(Atlas().compare(start, end))


@server.tool()
def analyze_series(
    dataset: str,
    metric: str,
    periods: StrictInt = 3,
    base: str | None = None,
    version: StrictInt | None = None,
    offset: StrictInt = 0,
    start: StrictInt | None = None,
    end: StrictInt | None = None,
    latest: StrictInt | None = None,
) -> dict[str, Any]:
    """Append yoy, mom, change, pp, moving_average, index or cagr. Use YYYY or YYYY-MM base. Missing exact periods stay null. After calculation, restrict to inclusive years and the latest N distinct periods."""
    if offset < 0:
        raise ValueError("Expected offset >= 0")
    with Kazakhstan(
        retries=1, warehouse=_archive_path() if version is not None else None
    ) as kz:
        return _bounded(
            result(
                kz.analyze(
                    dataset,
                    metric,
                    periods=periods,
                    base=base,
                    version=version,
                    start=start,
                    end=end,
                    latest=latest,
                ),
                offset=offset,
            )
        )


@server.tool()
def rank_regions(
    indicators: list[str],
    year: StrictInt,
    regions: list[str] | None = None,
    versions: dict[str, StrictInt] | None = None,
) -> dict[str, Any]:
    """Rank 2..12 BNS labour series or city housing series per period within a selection."""
    with Kazakhstan(
        retries=1, warehouse=_archive_path() if versions is not None else None
    ) as kz:
        return _bounded(
            result(
                kz.compare_regions(
                    indicators, year, regions=regions, versions=versions
                ),
                limit=500,
            )
        )


@server.tool()
def economy_report(
    start: StrictInt = 2015,
    end: StrictInt | None = None,
    versions: dict[str, StrictInt] | None = None,
) -> dict[str, Any]:
    """Return annual WDI report data and provenance. No filesystem writes."""
    with Kazakhstan(
        retries=1, warehouse=_archive_path() if versions is not None else None
    ) as kz:
        return _bounded(result(kz.economy_report(start, end, versions=versions)))


@server.tool()
def annual_panel(
    ids: list[str],
    start: StrictInt,
    end: StrictInt,
    snapshot: bool = False,
    regional: bool = False,
    offset: StrictInt = 0,
    versions: dict[str, StrictInt] | None = None,
    quality: str = "warn",
) -> dict[str, Any]:
    """Align 2..12 annual WDI, IMF, OWID, BNS labour or UN series for Kazakhstan. Regional mode aligns BNS labour or city housing. Snapshot only supports national WDI. Pass versions for every ID to replay the host archive offline."""
    if offset < 0:
        raise ValueError("Expected offset >= 0")
    _snapshot_ok(snapshot)
    with Kazakhstan(
        snapshot=snapshot,
        retries=1,
        quality=_quality_mode(quality),
        warehouse=_archive_path() if versions is not None else None,
    ) as kz:
        return _bounded(
            result(
                kz.panel(ids, start, end, regional=regional, versions=versions),
                limit=500,
                offset=offset,
            )
        )


@server.tool()
def housing_change(
    base: str, end: str, versions: dict[str, StrictInt] | None = None
) -> dict[str, Any]:
    """Nominal changes in city new, resale and rental prices between two YYYY-MM periods in Jan–Nov 2026. Pin all three versions for offline replay."""
    with Kazakhstan(
        retries=1, warehouse=_archive_path() if versions is not None else None
    ) as kz:
        return _bounded(result(kz.housing_change(base, end, versions=versions)))
