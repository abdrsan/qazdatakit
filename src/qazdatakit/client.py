from collections.abc import Callable
from copy import copy
from csv import Error as CSVError
from datetime import UTC, date, datetime
from functools import wraps
from pathlib import Path
from time import perf_counter
from typing import Any, Concatenate, ParamSpec, Self, TypeVar
from xml.etree.ElementTree import ParseError

import httpx
import pandas as pd
from defusedxml.common import DefusedXmlException

from .analytics import ECONOMY, calculate
from .catalog import (
    CANDIDATES,
    CATALOG,
    HOUSING,
    INTERNATIONAL,
    LABOUR,
    REGIONAL,
    UN_SERIES,
    WB,
    DataError,
    Dataset,
    FetchError,
)
from .connectors.international import annual
from .connectors.profile import benchmarks
from .connectors.public import bns, rates, wdi
from .connectors.regional import HousingCache, housing_city, parse_regional
from .connectors.workbooks import workbook
from .living import definition_changed, interval, manifest, validate_update
from .normalization import region as resolve
from .quality import (
    apply_flags,
    apply_panel_flags,
    labour_report,
    refresh_flags,
    validate_tolerance,
)
from .transport import NotModified, Transport
from .validation import validate as check
from .warehouse import ValueChange, Warehouse


class Demographics:
    def __init__(self, kz: "Kazakhstan"):
        self.kz = kz

    def population(
        self, start: int | None = None, end: int | None = None
    ) -> pd.DataFrame:
        return self.kz.get("population", start=start, end=end)

    def regional_population(
        self, region: str, start: int | None = None, end: int | None = None
    ) -> pd.DataFrame:
        return self.kz.get("regional_population", region=region, start=start, end=end)


class Economy:
    def __init__(self, kz: "Kazakhstan"):
        self.kz = kz

    def salary(
        self,
        start: int | None = None,
        end: int | None = None,
        *,
        region: str | None = None,
    ) -> pd.DataFrame:
        return self.kz.get("salary", start=start, end=end, region=region)

    def inflation(
        self, start: int | None = None, end: int | None = None
    ) -> pd.DataFrame:
        return self.kz.get("inflation", start=start, end=end)


class Finance:
    def __init__(self, kz: "Kazakhstan"):
        self.kz = kz

    def exchange_rates(
        self, on: str | None = None, currency: str | None = None
    ) -> pd.DataFrame:
        return self.kz.get("exchange_rates", on=on, currency=currency)


P = ParamSpec("P")
R = TypeVar("R")


def _network_batch(
    method: Callable[Concatenate["Kazakhstan", P], R],
) -> Callable[Concatenate["Kazakhstan", P], R]:
    @wraps(method)
    def run(self: "Kazakhstan", /, *args: P.args, **kwargs: P.kwargs) -> R:
        with self.net.batch():
            return method(self, *args, **kwargs)

    return run


class Kazakhstan:
    validate = staticmethod(check)

    def __init__(
        self,
        *,
        snapshot: bool = False,
        warehouse: str | Path | None = None,
        timeout: float = 20,
        retries: int = 2,
        request_budget: float = 45,
        batch_budget: float = 300,
        ttl: float = 900,
        transport: httpx.BaseTransport | None = None,
        quality: str = "warn",
    ):
        if quality not in ("warn", "strict", "raw"):
            raise ValueError("Expected quality mode warn, strict or raw")
        self.quality = quality
        self.snapshot = snapshot
        self._warehouse = Warehouse(Path(warehouse)) if warehouse else None
        self._housing_cache: HousingCache = {}
        self.net = Transport(
            timeout, retries, ttl, transport, request_budget, batch_budget
        )
        self.demographics = Demographics(self)
        self.economy = Economy(self)
        self.finance = Finance(self)

    def close(self) -> None:
        self._housing_cache.clear()
        self.net.cache.clear()
        self.net.http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    @staticmethod
    def sources() -> list[Dataset]:
        return list(CATALOG.values())

    @staticmethod
    def search(
        query: str = "",
        *,
        include_discovered: bool = False,
        category: str | None = None,
        provider: str | None = None,
        geography: str | None = None,
        status: str | None = None,
        year: int | None = None,
        latest_since: int | None = None,
    ) -> list[Dataset]:
        """Year filters use default numeric span evidence, which can contain gaps."""
        if status not in (None, "verified", "integrated", "discovered"):
            raise ValueError("Invalid catalog status")
        if len(query) > 256 or any(
            y is not None and (type(y) is not int or not 1 <= y <= 9999)
            for y in (year, latest_since)
        ):
            raise ValueError("Expected a short query and valid years")
        entries = {**CATALOG, **CANDIDATES} if include_discovered or status else CATALOG
        words = query.casefold().replace("ё", "е").split()
        matches = []
        for d in entries.values():
            if (
                (category and d.category != category)
                or (status and d.status != status)
                or (provider and provider.casefold() not in d.source.casefold())
                or (geography and geography.casefold() not in d.geography.casefold())
            ):
                continue
            if year is not None or latest_since is not None:
                if not d.live_check:
                    continue
                first = int(str(d.live_check["first_numeric"])[:4])
                last = int(str(d.live_check["last_numeric"])[:4])
                if (year and not first <= year <= last) or (
                    latest_since and last < latest_since
                ):
                    continue
            fields = (
                d.model_dump_json(exclude={"live_check", "releases"})
                .casefold()
                .replace("ё", "е")
            )
            if all(word in fields for word in words):
                matches.append(d)
        return matches

    @classmethod
    def related(cls, dataset_id: str) -> list[Dataset]:
        d = cls.describe(dataset_id)
        return [
            x
            for x in cls.search(category=d.category)
            if x.id != d.id
            and x.geography == d.geography
            and x.frequency == d.frequency
        ]

    def _store(self) -> Warehouse:
        if self._warehouse is None:
            raise ValueError("Set warehouse to a local SQLite path")
        return self._warehouse

    def cite(
        self, dataset_id: str, version: int | None = None, *, format: str = "text"
    ) -> str:
        """Cite a verified local capture or explicitly label a catalog reference."""
        from .citation import render

        return render(self.status(dataset_id, version), format)

    def status(self, dataset_id: str, version: int | None = None) -> dict[str, Any]:
        """Describe a local capture without contacting its publisher."""
        d = self.describe(dataset_id)
        if self._warehouse is None:
            if version is not None:
                raise ValueError("A version requires a warehouse")
            return manifest(d)
        store = self._store()
        history = store.history(dataset_id)
        state = store.state(dataset_id)
        if not history and version is None:
            return manifest(d, state=state)
        frame = apply_flags(
            store.read(
                dataset_id, version if version is not None else history[0]["version"]
            ),
            "warn",
        )
        v = frame.attrs["version"]
        entry = next(row for row in history if row["version"] == v)
        if state.get("version") != v:
            state = {"checked": entry["checked"]}
        return manifest(d, frame, state=state, newer=v != history[0]["version"])

    def _refresh_one(
        self,
        key: str,
        max_age: float,
        *,
        automatic: bool = False,
        history: list[dict[str, Any]] | None = None,
    ) -> tuple[int, str]:
        store = self._store()
        if history is None:
            history = store.history(key)
        prior = history[0] if history else None
        version = prior["version"] if prior else None
        old = store.read(key, version) if prior else None
        definition = self.describe(key)
        if old is not None and definition_changed(definition, old, identity_only=True):
            if self.quality == "strict":
                apply_flags(old, "strict")
            raise DataError("Archive definition differs from catalog")
        changed = old is not None and definition_changed(definition, old)
        state = store.state(key)
        if state.get("version") != version:
            state = {}
        if (
            prior
            and not changed
            and not state.get("failure")
            and 0
            <= (
                datetime.now(UTC) - datetime.fromisoformat(prior["checked"])
            ).total_seconds()
            < max_age
        ):
            if self.quality == "strict" and old is not None:
                apply_flags(old, "strict")
            return int(prior["version"]), "cached"
        validators = {} if changed else (state.get("validators") or {})
        fetched = state.get("fetched") or (prior["checked"] if prior else None)
        if old is not None and len(validators) == 1:
            url, headers = next(iter(validators.items()))
            if (
                set(headers) <= {"If-None-Match", "If-Modified-Since"}
                and headers
                and set(old.attrs.get("requests", {})) == {url}
            ):
                self.net.condition = (url, headers)
        try:
            try:
                frame = self.get(key)
            except NotModified:
                if old is None or version is None:
                    raise DataError(
                        "No verified version for conditional response"
                    ) from None
                apply_flags(old, self.quality)
                store.record_check(
                    key,
                    version,
                    datetime.now(UTC).isoformat(),
                    fetched,
                    None,
                    validators,
                )
                return version, "not_modified"
            validate_update(frame, old, automatic=automatic)
            urls = frame.attrs.get("requests", {})
            saved = (
                {
                    url: self.net.validators[url]
                    for url in urls
                    if self.net.validators.get(url)
                }
                if len(urls) == 1
                else {}
            )
            latest = store.save(frame, validators=saved, expected_version=version)
            return (
                latest,
                "created"
                if prior is None
                else "unchanged"
                if latest == version
                else "updated",
            )
        except (DataError, ValueError) as error:
            failure = (
                "fetch_failed" if isinstance(error, FetchError) else "update_rejected"
            )
            store.record_check(
                key,
                version,
                datetime.now(UTC).isoformat(),
                fetched,
                failure,
                validators,
            )
            raise
        finally:
            self.net.condition = None

    def _prepare_refresh(self, ids: list[str] | None) -> list[str]:
        if self.snapshot:
            raise ValueError("Sync requires remote mode")
        store = self._store()
        keys = list(CATALOG) if ids is None else ids
        if (
            not isinstance(keys, list)
            or not keys
            or not all(isinstance(key, str) for key in keys)
            or len(set(keys)) != len(keys)
        ):
            raise ValueError("Expected distinct dataset IDs")
        for key in keys:
            self.describe(key)
        store.initialize()
        self.net.cache.clear()
        self.net.validators.clear()
        return keys

    @_network_batch
    def sync(
        self, ids: list[str] | None = None, *, max_age: float = 86400
    ) -> dict[str, int]:
        """Refresh default selections. Each successful series commits independently."""
        if not 0 <= max_age < float("inf"):
            raise ValueError("Expected finite nonnegative max_age")
        return {
            key: self._refresh_one(key, max_age)[0]
            for key in self._prepare_refresh(ids)
        }

    @_network_batch
    def refresh(
        self, ids: list[str] | None = None, *, force: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Refresh due selections, retaining the last good version after a failure."""
        reports = {}
        keys = self._prepare_refresh(ids)
        old_interval = self.net.min_interval
        self.net.min_interval = 0.25
        try:
            for key in keys:
                history = self.history(key)
                try:
                    version, action = self._refresh_one(
                        key,
                        0 if force else interval(self.describe(key)),
                        automatic=True,
                        history=history,
                    )
                except (DataError, ValueError) as exc:
                    try:
                        fallback = self.status(key)
                    except (DataError, ValueError):
                        fallback = manifest(self.describe(key))
                        fallback["quality_warnings"].append("archive_unreadable")
                    if fallback["freshness_status"] == "CURRENT":
                        fallback["freshness_status"] = "UNKNOWN"
                    reports[key] = {
                        **fallback,
                        "action": "failed",
                        "error": str(exc),
                    }
                    continue
                report = {**self.status(key, version), "action": action}
                if action == "updated":
                    diff = self.revisions(key, history[0]["version"], version, limit=1)
                    report["changes"] = {
                        field: diff[field]
                        for field in (
                            "before",
                            "after",
                            "counts",
                            "value_change_counts",
                            "metadata_changed",
                        )
                    }
                reports[key] = report
        finally:
            self.net.min_interval = old_interval
        return reports

    def history(self, dataset_id: str) -> list[dict[str, Any]]:
        self.describe(dataset_id)
        return self._store().history(dataset_id)

    def local(self, dataset_id: str, version: int | None = None) -> pd.DataFrame:
        self.describe(dataset_id)
        return apply_flags(self._store().read(dataset_id, version), self.quality)

    @_network_batch
    def check_consistency(
        self,
        *,
        tolerance_pp: float = 0.15,
        versions: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        """Cross-check related labour series: published rates vs counts.

        Reads pinned archive versions when ``versions`` maps all three IDs,
        otherwise the local archive, otherwise live fetches. Returns
        mismatches above ``tolerance_pp`` percentage points and counts of
        compared and skipped region-period pairs. Each skipped pair includes
        the source IDs and reasons that prevented comparison. Archive reports
        include the versions actually read, suitable for pinned replay.
        """
        ids = (
            "labor.unemployed",
            "labor.regional_force",
            "labor.regional_unemployment",
        )
        validate_tolerance(tolerance_pp)
        # Diagnostics compare original observations even in strict mode.
        reader = copy(self)
        reader.quality = "raw"
        frames = {}
        for i in ids:
            if versions is not None:
                if type(versions.get(i)) is not int:
                    raise ValueError("Pin every labour ID to compare counts")
                frames[i] = self._store().read(i, versions[i])
            elif self._warehouse is not None:
                frames[i] = self._store().read(i, None)
            else:
                frames[i] = reader.get(i)
        archived = self._warehouse is not None
        # Use the loaded rows, not a second history lookup that could see a newer revision.
        fields: tuple[str, ...] = (
            "source",
            "url",
            "unit",
            "retrieved_at",
            "source_updated",
        )
        if archived:
            fields += ("digest", "digest_format", "integrity")
        return {
            "mode": "warehouse" if archived else "remote",
            "versions": {key: frame.attrs["version"] for key, frame in frames.items()}
            if archived
            else None,
            "inputs": {
                key: {field: frame.attrs.get(field) for field in fields}
                for key, frame in frames.items()
            },
            "rule": "labor.regional_unemployment = labor.unemployed / labor.regional_force * 100",
            "tolerance_pp": tolerance_pp,
            **labour_report(
                frames[ids[0]],
                frames[ids[1]],
                frames[ids[2]],
                tolerance_pp=tolerance_pp,
            ),
        }

    def verify_archive(self, dataset_id: str | None = None) -> dict[str, Any]:
        """Verify all stored versions or one dataset without modifying the archive."""
        if dataset_id is not None:
            self.describe(dataset_id)
        return self._store().verify(dataset_id)

    def upgrade(self, dataset_id: str | None = None) -> dict[str, int]:
        """Re-digest legacy archive rows after v1 verification. See Warehouse.upgrade."""
        if dataset_id is not None:
            self.describe(dataset_id)
        return self._store().upgrade(dataset_id)

    def revisions(
        self,
        dataset_id: str,
        before: int,
        after: int,
        *,
        limit: int = 100,
        offset: int = 0,
        value_change: ValueChange | None = None,
    ) -> dict[str, Any]:
        """Compare archived rows, optionally filtering shared keys by value change before paging."""
        self.describe(dataset_id)
        return self._store().revisions(
            dataset_id, before, after, limit, offset, value_change=value_change
        )

    def housing_change(
        self,
        base: str = "2026-01",
        end: str = "2026-11",
        *,
        versions: dict[str, int] | None = None,
    ) -> pd.DataFrame:
        """City-level nominal percent changes against an exact base month."""
        periods = CATALOG["housing.prices"].releases
        if base not in periods or end not in periods or base >= end:
            raise ValueError("Choose two ordered months from January to November 2026")
        panel = self.panel(list(HOUSING), 2026, 2026, regional=True, versions=versions)
        start = panel[panel.date == base].set_index("region")
        out = panel[panel.date == end].copy()
        out["base_date"] = base
        for key in HOUSING:
            ref = out.region.map(start[key])
            out[key + "_base"] = ref
            out[key + "_pct"] = (out[key] / ref.where(ref > 0) - 1) * 100
        out.attrs.update(
            methodology="100 × (end / base − 1), nominal city averages in KZT/m². Missing or zero base gives null. Changes in dwelling mix can affect averages. No inflation or quality adjustment.",
            base=base,
            end=end,
        )
        return out.reset_index(drop=True)

    calculate = staticmethod(calculate)

    @staticmethod
    def yoy(frame: pd.DataFrame) -> pd.DataFrame:
        return calculate(frame, "yoy")

    @staticmethod
    def mom(frame: pd.DataFrame) -> pd.DataFrame:
        return calculate(frame, "mom")

    @staticmethod
    def cagr(frame: pd.DataFrame, base: str | None = None) -> pd.DataFrame:
        return calculate(frame, "cagr", base=base)

    @staticmethod
    def moving_average(frame: pd.DataFrame, periods: int = 3) -> pd.DataFrame:
        return calculate(frame, "moving_average", periods=periods)

    def analyze(
        self,
        dataset: str,
        metric: str,
        *,
        periods: int = 3,
        base: str | None = None,
        version: int | None = None,
        start: int | None = None,
        end: int | None = None,
        latest: int | None = None,
    ) -> pd.DataFrame:
        """Compute on full history, then select inclusive years and the last N distinct periods."""
        lo = 1 if start is None else start
        hi = 9999 if end is None else end
        if type(lo) is not int or type(hi) is not int or not 1 <= lo <= hi <= 9999:
            raise ValueError("Invalid year bounds")
        if latest is not None and (type(latest) is not int or latest < 1):
            raise ValueError("Expected latest >= 1")
        frame = self.get(dataset) if version is None else self.local(dataset, version)
        out = calculate(frame, metric, periods=periods, base=base)
        if start is None and end is None and latest is None:
            return out
        mask = out["date"].astype(str).str[:4].astype(int).between(lo, hi)
        if latest is not None:
            labels = sorted(out.loc[mask, "date"].unique())[-latest:]
            mask &= out["date"].isin(labels)
        selected = out.loc[mask].copy().reset_index(drop=True)
        calculation = dict(out.attrs["calculation"])
        calculation.update(
            start=start,
            end=end,
            latest=latest,
            missing=int(selected[metric].isna().sum()),
            scope="Calculated before period selection",
        )
        if out.attrs.get("quality_flags"):
            calculation["input_issues"] = sorted(
                {f["id"] for f in out.attrs["quality_flags"]}
            )
        selected.attrs["calculation"] = calculation
        if end is not None:
            selected.attrs["historical_selection"] = True
        if len(selected) != len(out) and "full_history" in selected.attrs:
            selected.attrs["full_history"] = False
        return refresh_flags(selected)

    def compare_regions(
        self,
        indicators: list[str],
        year: int,
        *,
        regions: list[str] | None = None,
        versions: dict[str, int] | None = None,
    ) -> pd.DataFrame:
        """Rank published values within each exact period and selected geography."""
        names = None
        if regions is not None:
            lookup = housing_city if set(indicators) <= set(HOUSING) else resolve
            names = [lookup(r) for r in regions]
            if (
                not names
                or None in names
                or "Kazakhstan" in names
                or len(set(names)) != len(names)
            ):
                raise ValueError("Choose distinct recognized regions or cities")
        frame = self.panel(indicators, year, year, regional=True, versions=versions)
        if names is not None:
            if not set(names) <= set(frame.region):
                raise ValueError("Region unavailable in selected release")
            frame = frame.loc[frame.region.isin(names)].copy().reset_index(drop=True)
        if frame.empty:
            raise ValueError("No comparable regions")
        for key in indicators:
            frame[key + "_rank"] = (
                frame.groupby("date")[key]
                .rank(method="min", ascending=False)
                .astype("Int64")
            )
        frame.attrs.update(
            ranking="Descending values within selected regions per period. Ties share the minimum rank. Missing observations are unranked. Higher does not imply better.",
            versions=versions,
        )
        return frame

    def economy_report(
        self,
        start: int = 2015,
        end: int | None = None,
        *,
        output: str | Path | None = None,
        versions: dict[str, int] | None = None,
    ) -> pd.DataFrame:
        """Annual WDI panel, optionally written to a new local workbook."""
        from .output import export

        if output is not None:
            target = Path(output)
            if target.suffix != ".xlsx":
                raise ValueError("Use a new .xlsx path")
            for path in (target, Path(str(target) + ".meta.json")):
                if path.exists() or path.is_symlink():
                    raise FileExistsError(
                        f"{path} already exists. Choose a new workbook name."
                    )
            if not target.parent.is_dir():
                raise FileNotFoundError(f"Missing output directory: {target.parent}")
        frame = self.panel(
            list(ECONOMY),
            start,
            date.today().year - 1 if end is None else end,
            versions=versions,
        )
        frame.attrs.update(versions=versions, report="economy")
        if output is not None:
            export(frame, output)
        return frame

    @_network_batch
    def panel(
        self,
        ids: list[str],
        start: int,
        end: int,
        *,
        regional: bool = False,
        versions: dict[str, int] | None = None,
    ) -> pd.DataFrame:
        """Outer-align annual values or replay pinned local versions. No conversion, interpolation or summation."""
        if (
            not 2 <= len(ids) <= 12
            or len(set(ids)) != len(ids)
            or type(start) is not int
            or type(end) is not int
            or not 1960 <= start <= end <= date.today().year
        ):
            raise ValueError("Choose 2..12 distinct indicators and ordered years")
        if versions is not None and (
            self.snapshot
            or not isinstance(versions, dict)
            or any(type(versions.get(i)) is not int for i in ids)
        ):
            raise ValueError("Pin every requested ID and disable snapshot mode")
        if self.snapshot and not all(self.describe(i).url.startswith(WB) for i in ids):
            raise ValueError("Snapshot panels support WDI only")
        # Share transport and verified storage without changing the caller's mode.
        # Strict checks must wait until country rows and other years are removed.
        reader = copy(self)
        reader.quality = "raw"
        if regional:
            return apply_panel_flags(
                reader._regional_panel(ids, start, end, versions), self.quality
            )
        if not all(
            self.describe(i).url.startswith(WB)
            or i in LABOUR
            or i in UN_SERIES
            or i in INTERNATIONAL
            for i in ids
        ):
            raise ValueError(
                "Only national annual WDI, IMF, OWID, UN and BNS labour series can be aligned here"
            )
        out = pd.DataFrame({"date": [str(y) for y in range(start, end + 1)]})
        out["country_iso3"] = "KAZ"
        provenance = {}
        for i in ids:
            if versions is None:
                frame = reader.get(
                    i,
                    start=start,
                    end=end,
                    region="Kazakhstan" if i in LABOUR else None,
                )
            else:
                frame = reader.local(i, versions[i])
                frame = frame[
                    (frame.region == "Kazakhstan")
                    & frame.date.astype(int).between(start, end)
                ]
            if frame.date.duplicated().any():
                raise DataError("Ambiguous national key")
            provenance[i] = dict(frame.attrs)
            out[i] = out.date.map(frame.set_index("date").value)
        out.attrs.update(
            series=provenance,
            frequency="annual",
            country_iso3="KAZ",
            mixed_revisions=len({m["source_updated"] for m in provenance.values()}) > 1,
            warning="Annual labels only. Check release dates, definitions and units. Missing cells are not zero.",
        )
        return apply_panel_flags(out, self.quality)

    def _regional_panel(
        self, ids: list[str], start: int, end: int, versions: dict[str, int] | None
    ) -> pd.DataFrame:
        labour = set(ids) <= set(LABOUR)
        if not labour and not set(ids) <= set(HOUSING):
            raise ValueError("Choose only BNS labour or only city housing indicators")
        if (
            labour
            and not 2001 <= start <= end <= 2025
            or not labour
            and (start, end) != (2026, 2026)
        ):
            raise ValueError("Outside the comparable workbook years")
        frames = []
        area_codes = []
        provenance = {}
        for key in ids:
            if versions is None:
                frame = self.get(key, start=start, end=end)
            else:
                frame = self.local(key, versions[key])
                frame = frame[frame.date.str[:4].astype(int).between(start, end)]
            provenance[key] = dict(frame.attrs)
            selected = frame[frame.geography_level != "country"]
            if labour:
                area_codes.append(selected[["region", "kato_current"]])
            series = selected.set_index(["date", "region"]).value.rename(key)
            if not series.index.is_unique:
                raise DataError("Ambiguous regional key")
            frames.append(series)
        joined = pd.concat(frames, axis=1, join="outer").sort_index().reset_index()
        if labour:
            codes = pd.concat(area_codes).drop_duplicates()
            if codes.region.duplicated().any():
                raise DataError("Inconsistent KATO lookups across labour releases")
            joined["kato_current"] = joined.region.map(
                codes.set_index("region").kato_current
            )
        joined.attrs.update(
            series=provenance,
            frequency="annual" if labour else "monthly",
            geography=self.describe(ids[0]).geography,
            boundary_review=labour and start < 2022,
            methodology_review=labour
            and (
                start < 2015 <= end
                or ("labor.regional_youth" in ids and start < 2023 <= end)
            ),
            warning="Exact publisher periods and normalized labels. No national totals. Do not sum overlapping historical territories or infer historical KATO validity.",
        )
        return joined

    @staticmethod
    def describe(dataset_id: str) -> Dataset:
        if dataset_id not in CATALOG:
            raise ValueError("Unknown dataset. Use qazdata sources.")
        return CATALOG[dataset_id]

    @_network_batch
    def get(
        self,
        dataset_id: str,
        *,
        start: int | None = None,
        end: int | None = None,
        region: str | None = None,
        on: str | None = None,
        currency: str | None = None,
    ) -> pd.DataFrame:
        d = self.describe(dataset_id)
        if self.snapshot and not d.url.startswith(WB):
            raise ValueError(
                "Snapshot mode supports WDI only. Use Atlas for local BNS data."
            )
        evidence: dict[str, Any] = {"mode": "remote"}
        fx = d.id == "exchange_rates"
        if fx and any(x is not None for x in (start, end, region)):
            raise ValueError("Use on and currency for FX")
        if not fx and (on is not None or currency is not None):
            raise ValueError("Annual data accepts year bounds")
        if (
            region is not None
            and d.id not in REGIONAL
            and d.id
            not in (
                "regional_population",
                "population_recast",
                "salary",
            )
        ):
            raise ValueError("Use a regional dataset")
        if region is not None and not isinstance(region, str):
            raise ValueError("Expected region as a string")
        area = resolve(region if region is not None else "Kazakhstan")
        if d.id in HOUSING and region:
            area = housing_city(region)
        if not area:
            raise ValueError("Unknown region")
        if area == "South Kazakhstan" and d.id == "population_recast":
            raise ValueError("South Kazakhstan has no separate recast series")
        lo = 1 if start is None else start
        hi = 9999 if end is None else end
        if type(lo) is not int or type(hi) is not int or not 1 <= lo <= hi <= 9999:
            raise ValueError("Invalid year bounds")
        day = date.fromisoformat(on) if on is not None else None
        if day and day.isoformat() != on:
            raise ValueError("Expected YYYY-MM-DD")
        self.net.requests = {}
        updated = None
        try:
            if d.id in INTERNATIONAL:
                rows, updated, extra = annual(self.net, d)
                evidence.update(extra)
            elif d.id in UN_SERIES:
                rows = benchmarks(self.net.read(d.url), d)
            elif d.id in REGIONAL:
                if d.releases:
                    rows = []
                    for period, url in d.releases.items():
                        batch, extra = parse_regional(
                            self.net.read(url),
                            d,
                            period,
                            housing_cache=self._housing_cache,
                        )
                        rows.extend(batch)
                else:
                    rows, extra = parse_regional(self.net.read(d.url), d)
                evidence.update(extra)
                updated = extra.get("workbook_updated")
            elif fx:
                rows = rates(self.net, day)
            elif d.id in ("population_recast", "salary"):
                rows, updated = workbook(self.net, d, area)
            elif d.id == "regional_population":
                rows = bns(self.net, area)
            else:
                rows, updated, evidence = wdi(
                    self.net, d, snapshot=self.snapshot, start=start
                )
        except (
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
            ValueError,
            ParseError,
            CSVError,
            DefusedXmlException,
            OverflowError,
        ) as exc:
            for url in self.net.requests:
                self.net.cache.pop(url, None)
            raise DataError(
                f"{d.source} response contract failed ({type(exc).__name__})"
            ) from exc
        except DataError:
            for url in self.net.requests:
                self.net.cache.pop(url, None)
            raise
        if region is not None and d.id in REGIONAL:
            rows = [r for r in rows if r["region"] == area]
            if not rows:
                raise ValueError("Area unavailable for dataset")
        if self.snapshot and not evidence["full_history"]:
            first, last = evidence["observed_range"]
            if (start is not None and lo < first) or hi < first:
                raise ValueError(
                    f"Requested range predates saved WDI page. Available years: {first}–{last}"
                )
        df = pd.DataFrame(rows)
        df["raw_value"] = pd.Series([r["raw_value"] for r in rows], dtype=object)
        if not fx:
            df = df[df.date.str[:4].astype(int).between(lo, hi)]
            if d.id in ("population", "regional_population", "population_recast"):
                df = df.astype({"value": "Int64"})
        elif currency is not None:
            df = df[df.currency == currency.upper()]
            if df.empty:
                raise ValueError("Currency absent from selected feed")
        df = df.sort_values("date", kind="stable").reset_index(drop=True)
        metadata: dict[str, Any] = {
            **d.model_dump(),
            **evidence,
            "url": next(iter(self.net.requests)) if fx else d.url,
            "requests": dict(self.net.requests),
            "historical_selection": on is not None
            or end is not None
            or area == "South Kazakhstan",
            "filters": {
                "start": start,
                "end": end,
                "region": region,
                "on": on,
                "currency": currency,
            },
            "retrieved_at": max(self.net.requests.values(), default=None),
            "source_updated": updated,
            "columns": list(df),
        }
        df.attrs.update(metadata)
        return apply_flags(df, self.quality)

    @_network_batch
    def compare_population(
        self, region: str = "Kazakhstan", start: int = 2009, end: int | None = None
    ) -> dict[str, Any]:
        """Compare year labels without asserting geographical equivalence."""
        left = self.get("regional_population", region=region, start=start, end=end)
        right = self.get("population_recast", region=region, start=start, end=end)
        if left.date.duplicated().any() or right.date.duplicated().any():
            raise DataError("Ambiguous population periods")
        series: list[dict[str, int | None]] = []
        for frame in (left, right):
            series.append(
                {
                    str(year): None if pd.isna(value) else int(value)
                    for year, value in zip(
                        frame["date"].tolist(), frame["value"].tolist(), strict=True
                    )
                }
            )
        a, b = series
        rows = []
        for year in sorted(a.keys() | b.keys()):
            x, y = a.get(year), b.get(year)
            delta = None if x is None or y is None else y - x
            status = (
                "only_xlsx"
                if year not in a
                else "only_json"
                if year not in b
                else "missing"
                if delta is None
                else "different"
                if delta
                else "equal"
            )
            rows.append(
                {
                    "date": year,
                    "json": x,
                    "xlsx": y,
                    "xlsx_minus_json": delta,
                    "status": status,
                }
            )
        return {
            "region": resolve(region),
            "unit": "people",
            "sources": [dict(f.attrs) for f in (left, right)],
            "quality": [check(f).model_dump() for f in (left, right)],
            "rows": rows,
            "warning": "Same year labels can refer to different boundaries and revisions. Differences are not population growth.",
        }

    def health(self, dataset_id: str) -> dict[str, Any]:
        self.net.cache.clear()
        return self._probe(dataset_id)

    @_network_batch
    def health_all(self) -> list[dict[str, Any]]:
        """Start cold, reuse shared resources, report every ID including failures."""
        self.net.cache.clear()
        return [self._probe(d.id) for d in self.sources()]

    def _probe(self, dataset_id: str) -> dict[str, Any]:
        d = self.describe(dataset_id)
        if self.snapshot:
            raise ValueError("Live health requires remote mode")
        t = perf_counter()
        try:
            df = self.get(dataset_id)
            result: dict[str, Any] = {
                **{str(k): v for k, v in df.attrs.items()},
                "available": True,
                "status": "ok",
                "quality": check(df).model_dump(),
            }
        except DataError as exc:
            result = {
                **d.model_dump(),
                "available": False,
                "error": str(exc),
                "status": "fetch_failed"
                if isinstance(exc, FetchError)
                else "contract_failed",
                "requests": dict(self.net.requests),
            }
        return {**result, "elapsed_ms": round((perf_counter() - t) * 1000)}
