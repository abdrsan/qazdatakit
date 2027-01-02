# Python API and FAQ

Install from the [checkout](../README.md). Use one context-managed Kazakhstan client per worker. Call close() if managing its lifetime manually. It is synchronous and mutable.

|Call|Contract|
|---|---|
|Kazakhstan(timeout=20, retries=2, ttl=900, request_budget=45, batch_budget=300)|HTTPX phase timeout in seconds, 0–5 retries, in-memory seconds. Zero TTL disables retention.|
|kz.search("халық")|Local substring query returning Dataset models. Empty search lists all.|
|kz.describe("population")|Dataset model with publisher, unit, URL, indicator and caveats.|
|kz.get("population", start=2020, end=2024)|Inclusive integer years. Also supports inflation and regional_population. Empty year selections return an empty frame with a warning on validation.|
|kz.demographics.regional_population("Almaty Region", start=2020)|One BNS total per year. Generic get defaults to Kazakhstan. Choose Almaty for the city.|
|kz.demographics.population() and kz.economy.inflation()|World Bank annual national data.|
|kz.finance.exchange_rates(on="2024-01-15", currency="USD")|One ISO calendar day or the effective RSS day if omitted. Omit currency for all.|
|kz.validate(df, required=("date",), unique=("date",))|Pydantic Report. Call model_dump() for a dictionary. The default keys combine period with geography or currency on SDK frames.|
|kz.health("population")|Clear cache and time the full request and decode. Inspect available and quality separately.|

An observation frame has date strings (YYYY, YYYY-MM for housing or YYYY-MM-DD for deposits and FX), value, raw_date, raw_value and either currency plus nominal or region plus raw_region. BNS regional_population adds term_id. Other workbooks use different geography fields. df.attrs includes requests with UTC timestamps, filters, unit and source_updated when known. Persist metadata separately before joins or exports. Raw JSON numeric values are decoded numbers. Use original XML strings and nominal for exact decimal arithmetic. Invalid contracts raise DataError. Invalid filters raise ValueError.

```python
from qazdatakit import Kazakhstan
from qazdatakit.geography import current_kato
from qazdatakit.output import export

with Kazakhstan() as kz:
    df = kz.demographics.regional_population("Ақмола облысы")
    print(current_kato("Ақмола облысы"))
    export(df, "akmola.csv")
```

Exports create a new file. XLSX preserves literal text such as `#N/A` and rejects text cells or headers over 32,767 characters. Use CSV or JSON for longer strings. CSV, JSON and XLSX (openpyxl) need core only. Install the export extra for Parquet. The polars extra supports conversion via `import polars as pl` and `pl.from_pandas(df)`. Pandas attrs are separate from the table. CLI fetch supports offset and limit (1–500), and quality covers the entire selection. Health exits 1 on source failure. User and fetch errors return 2. Quality warnings are JSON data.

### Network budgets and grouped health

`request_budget` limits the time spent waiting on one URL across all attempts.
`batch_budget` shares a deadline across nested requests in one operation.
Both are positive finite seconds. The CLI accepts `--request-budget` and
`--batch-budget` on fetch, export, panel, housing-change, sync and health.
For example, `qazdata health --request-budget 30 --batch-budget 180`.
The deadline limits network waits. It cannot interrupt a running parser,
filesystem operation or OS resolver. A late download cannot populate the
cache. The same URL cannot start again while its previous call is pending.
At four pending calls the client refuses new downloads until one finishes.

`kz.health_all()` starts with an empty HTTP cache. Successful downloads
follow the usual reuse policy. A failed URL yields a failure for each
dependent series without repeating the request in this batch. Inspect
`available`, `error` and `quality` separately. Use `kz.health(id)` for a
fresh probe. A publisher outage never triggers automatic snapshot fallback.

OWID indicators share the parsed codebook and Kazakhstan rows within one client while the HTTP responses are reusable. Expiry, eviction or closing the client releases the corresponding cached results. With zero TTL or a publisher restriction such as `no-store`, successive indicators may require separate downloads.

### Reading mixed raw fields from Parquet

When a raw column mixes types, the exporter writes JSON scalars for its
non-null cells and keeps nulls as nulls. For example a footnoted year can
remain a string alongside integer years. The sidecar and Parquet attrs
record the affected columns. Decode once after reading the file.

```python
import json
import pandas as pd

frame = pd.read_parquet("labour.parquet")
for name in frame.attrs.pop("raw_encodings", {}):
    frame[name] = pd.Series(
        [None if pd.isna(v) else json.loads(v) for v in frame[name]],
        index=frame.index, dtype=object,
    )
frame.attrs.pop("raw_encoding", None)
```

### Why is stale null?

A selected historical end year or FX day has no implicit freshness target. Pass max_age_days explicitly to override. For unbounded SDK queries the default is 730 days for annual observations, 92 days for monthly observations and seven days for daily observations. Annual dates use December 31 except population_recast (January 1). latest retains the newest valid label. latest_value_period tracks the newest dated finite number across the whole selection before pagination. A gap triggers latest_without_value. Age uses the latter period and stays null if no finite observation exists. Date-only inputs retain label-based checks. Individual currencies or regions may have gaps even when another series is current. It does not prove publication timeliness. Future dates are flagged separately. today can inject a reference date.

### Which format should I open in Excel?

Choose XLSX to preserve Unicode text, column boundaries and numeric cells. CSV uses UTF-8 and commas. If importing CSV, select those settings and check the preview. Keep the original CSV unchanged for validation. Spreadsheet software can rewrite it on save.

### How do I check an archive without changing it?

Run `qazdata verify local/kz.sqlite` for the whole archive or `qazdata verify local/kz.sqlite population` for a single dataset. In a client configured with a warehouse, call `kz.verify_archive()` or `kz.verify_archive("population")`. The report contains `checked`, `counts` and one status per saved version in `versions`.

|Status|Meaning|
|---|---|
|v2|Records, stable metadata and the stored column type map match the saved digest.|
|v1-legacy|Records and stable metadata match. The original check excluded column types.|
|v2-migrated|The current check covers types but the original capture did not.|
|rejected|A saved version failed the digest or format check. Investigate before replay.|

Exit 0 means no versions were rejected. Legacy and migrated versions still need review. Exit 1 means at least one rejection and retains the JSON report. Exit 2 indicates a command or archive error, including no matching versions.

Verification reads one SQLite snapshot without writing. For v1 and migrated versions it reconstructs the stored columns in memory and checks that converting back preserves the original JSON values and scalar types. A missing column, unsupported type or lossy conversion produces `status=rejected` with `reason=incompatible_types`. Replay refuses the incompatible version and upgrade skips it. The legacy check supports object, string, boolean and standard integer and floating-point columns. It cannot identify a different dtype that preserves every stored value. Compare the type map against a trusted capture before upgrading. A matching digest does not establish publisher authenticity, statistical accuracy, or the integrity of all SQLite fields. Compare against trusted sources when needed.

### Why were unemployment comparisons skipped?

Run `qazdata labour-check local/kz.sqlite` against an existing archive containing `labor.unemployed`, `labor.regional_force` and `labor.regional_unemployment`. Pass `--versions` with the JSON version map from sync for pinned replay. The default uses the latest stored version of each series. Use `--tolerance-pp` to change the 0.15 percentage point threshold.

With `Kazakhstan(warehouse="local/kz.sqlite")`, call `kz.check_consistency()` for the same report. The SDK fetches live sources if no warehouse or pins are supplied. The CLI requires an archive and never refreshes it. Read `compared`, `skipped`, `mismatches` and `skipped_details` together. A successful command can report mismatches. See [the quality policy](../DATA_QUALITY_POLICY.md) for reason codes.

### How do I repeat a labour comparison after an archive refresh?

Save the report's `versions` and `tolerance_pp` together. Version numbers are local to the same archive. A report with `mode=remote` has `versions=null` and cannot be replayed from those fields. For a reproducible comparison, archive all three series before calculating.

```python
from qazdatakit import Kazakhstan

with Kazakhstan(warehouse="local/kz.sqlite") as kz:
    report = kz.check_consistency()
    replay = kz.check_consistency(
        versions=report["versions"], tolerance_pp=report["tolerance_pp"]
    )
```

Inspect `inputs` by dataset ID for publisher, URL, unit, retrieval time and publisher update date when available. Archive entries include digest, digest format and any integrity warning. Legacy v1 checks did not cover column types. A pinned version identifies the stored input and does not guarantee a common publisher revision date across indicators.

### Can I validate my CSV?

Use `qazdata validate population.csv --require-metadata --fail-on-issues` to enforce both checks in scripts. Each flag works independently.

- `--require-metadata` rejects generic CSVs with exit 2. A matching dataset or panel sidecar is required. The Python equivalent is `read_csv_export(path, require_metadata=True)` from `qazdatakit.output`.
- `--require-continuous` counts missing internal periods as `missing_periods` or `missing_periods.<id>` for panels. Use `validate(frame, require_continuous=True)` in Python. Combine the CLI flag with `--fail-on-issues` to return 1.
- `--require-latest-groups` counts groups missing a finite value at the latest valid date in the selection. Combine with `--fail-on-issues` for exit 1. The SDK equivalent is `validate(frame, require_latest_groups=True)`. Reports always list `missing_latest_groups` for grouped observations or under each regional panel indicator. Only labels present in the selection are considered. Without a valid date there is no reference period. This check does not infer an expected region list or assess age. Historical regions can legitimately stop reporting.
- `--fail-on-issues` returns 1 when the report has `ok=false`, including missing values or known publisher issues. The complete report stays on stdout. Without this flag a completed report returns 0 regardless of findings.
- Input and metadata errors return 2 and a JSON error on stderr. For generic CSVs, a clean report covers only the checks available without catalog metadata.

CSV validation preserves kato_current as text, including when other rows have blank codes. With matching exchange_rates metadata, raw_value retains the quoted digits and trailing zeros while value remains numeric.

Keep the adjacent .meta.json for dataset and panel exports. For panels, `scope=panel` means the CLI verified the CSV against the series IDs, frequency and geography, then reapplied per-series numeric rules and known issues. Older panel exports without a digest must be exported again. The CLI checks the dataset ID, columns and CSV digest before applying catalog rules and recomputing known issues. Re-export legacy files with sidecars lacking a digest. Without metadata, scope=generic only profiles the CSV. A digest checks accidental mismatch, not authenticity.

The `period_gaps` list gives the group, bounding observations (`after` and `before`) and number of missing periods. For panels check `series_freshness` by indicator. A missing row, a null and a non-finite value all leave a gap when bounded by finite observations. Existing cell checks still apply. A gap does not establish a publisher error. No values are imputed. Annual and monthly frequencies are supported, including full dates for monthly series. Without metadata only consistent YYYY or YYYY-MM numeric observation labels imply a cadence. Daily series and declared annual benchmarks are skipped. An empty list can also mean insufficient observations.

For housing, use publisher city names or Aktobe / Ақтөбе and Kostanay / Қостанай. The suffix қаласы is accepted. Region filters outside housing are unchanged. Validation and export refresh inherited warning positions after pandas slices. check_consistency compares publisher observations even in strict mode.

Missing cells and duplicates are checked on any flat CSV. date, value and region enable additional checks. SDK metadata enables stricter schema, type and domain checks. Negative inflation is allowed. No statistical outlier scoring, silent imputation or boundary harmonization.

### Why are some sources missing?

The default search returns integrated datasets. Use `include_discovered=True` to inspect metadata and leads. Procurement and eGov are pending access work.

### How do I repeat an analysis offline?

Open `Kazakhstan(warehouse="local/kz.sqlite")` and save the version map from `sync(ids)`. Use `local(dataset_id, version)` for one series, or pass `versions` to `panel` and `housing_change`. Read `history(dataset_id)` newest first and use `revisions(dataset_id, before, after, limit=100, offset=0)` to compare captures. See [replay examples](catalog.md#replay-and-compare-versions).

### Which pagination values does MCP accept?

MCP pagination arguments `limit` and `offset` require JSON integers. Boolean values, strings and floating-point numbers are rejected.

## Living datasets

See the [refresh and citation guide](living.md) for Kazakhstan.refresh, status, cite, pinned local DataFrames, revisions, failure handling and machine-readable manifests.

## Analytics

Development version 0.1.0a2 adds the following operations.

```python
from qazdatakit import Kazakhstan

with Kazakhstan() as kz:
    pop = kz.get("population", start=2015, end=2025)
    print(kz.yoy(pop)[["date", "value", "yoy"]])
    print(kz.cagr(pop, base="2015").tail())
    print(kz.calculate(pop, "index", base="2015").tail())
    print(kz.analyze("inflation", "pp").tail())
    print(kz.compare_regions(
        ["labor.employed", "labor.regional_unemployment"], 2025,
        regions=["Астана", "Алматы", "Шымкент"]
    ))
    kz.economy_report(2015, 2025, output="economy.xlsx")
```

calculate(frame, metric) preserves observations and appends a nullable column named after the metric. analyze(dataset, metric) fetches the frame first. Use version with a warehouse for offline analysis. Dates must be YYYY or YYYY-MM. Comparisons stay within the same region and currency. Missing references stay null.

|Metric|Definition|
|---|---|
|yoy, mom|Percent change from the same period one year ago or the preceding month. MoM needs monthly data.|
|change, pp|Difference from the preceding period in original units or percentage points for percent series.|
|moving_average|Mean of a complete trailing window including the current observation. Pass periods from 1 to 1200, default 3.|
|index|100 times the value divided by the specified base period value.|
|cagr|Annualized compound growth in percent since the base or first numeric period per group. Uses positive endpoints and elapsed calendar time, even across gaps.|

Ratios require a positive denominator. For rates, use pp to compare percentage points. Interpret changes across boundary and methodology breaks with care.

compare_regions uses 2–12 compatible BNS series. Choose labour for one year in 2001–2025 or city housing for 2026. Rank 1 is the highest value within the selected locations for each period. Ties share rank and leave gaps. Missing values have no rank. Higher unemployment does not indicate better outcomes.

economy_report aligns WDI population, GDP, GDP per capita, GDP growth and inflation from 2015 through the preceding year by default. Each series has its own latest numeric period. The optional new XLSX file and JSON sidecar are private. Both panel operations accept versions for every series. CLI archive replay takes --warehouse and --versions together, including for analyze.

### Recent periods and gaps

```sh
qazdata analyze population yoy --start 2020 --end 2025 --latest 3
qazdata analyze housing.rent moving_average --periods 3 --latest 2
```

In Python use `kz.analyze("population", "yoy", start=2020, end=2025, latest=3)`. MCP accepts the same optional arguments on `analyze_series`. The calculation uses the entire input first, including the original CAGR base and earlier reference periods. Output years are inclusive. Then the most recent N distinct dates are kept across all locations, before pagination. A missing value keeps its date and remains null. An absent period is never filled. A source issue outside the output can still affect calculations. Check `metadata.calculation.input_issues` for known issues anywhere in the input. Strict mode checks the whole input.
