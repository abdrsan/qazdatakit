# Kazakhstan Data Catalog · 2026-12-28

Run from the checkout after `uv sync --locked --all-extras` and activating .venv. No account is needed for the integrated endpoints. The SDK, CLI and MCP use the same catalog and fetch path.

|Status|Count|Evidence|
|---|---:|---|
|integrated|100|Remote request, contract validation and at least one numeric observation per ID|
|verified|84|83 HDX package descriptions with resources and one Geofabrik listing. File contents not validated|
|discovered|10|Publisher leads. No fetch support|

Run `qazdata search "Добыча" --include-discovered` to find OWID coal, gas
and oil production. The local CSV has 40 numeric years per fuel from 1985
through 2024 in TWh. Values before 1992 may be retrospective. These three
entries remain search-only pending live verification.

These counts describe addressable measures. They include 47 World Bank indicators, 14 BNS series, two National Bank series, six UN Data benchmarks, ten IMF WEO measures and 21 OWID Energy measures. Three housing measures share monthly files and six UN measures share a page. The population JSON and recast workbook remain distinct products. International distributors may use the same underlying national statistics.

`Kazakhstan.search("", include_discovered=True)` returns all entries. Search by category with `category="housing"`. Local labels may be project translations. Unknown definitions or terms stay null or unknown. HDX refresh_code is the source's schedule field, distinct from observation frequency. Thematic assignments for HDX are keyword estimates. The frozen [live summaries](../src/qazdatakit/live_checks.json) record selection, row count, numeric count, non-null limits and UTC retrieval. A time span can contain gaps. `live_check` is historical evidence even on an offline result. Inspect `mode`, `requests`, `source_updated` and `raw_date` for the actual query.

## Find and archive data

Use `kz.search("борышы", provider="IMF", year=2024, latest_since=2025)`. Provider and geography are case-insensitive substrings. Try `geography="cities"`, `status="verified"` or `kz.related("housing.rent")`. Related entries share topic, geography and frequency. Year and freshness use the numeric span in the packaged default check. A gap inside it is possible. Use `get` to confirm observations and inspect `df.dtypes`, `df.head()` and `df.attrs`. The IMF outlook lead describes the broader portal. Its ten approved variables are separate integrated entries.

```python
from qazdatakit import Kazakhstan

with Kazakhstan(warehouse="local/kz.sqlite") as kz:
    ids = ["housing.prices", "housing.resale", "housing.rent"]
    pins = kz.sync(ids)
    print(kz.history("housing.rent"))
    print(kz.local("housing.rent", pins["housing.rent"]).head())
    changes = kz.housing_change("2026-01", "2026-11", versions=pins)
    print(changes[["region", "housing.rent_base", "housing.rent", "housing.rent_pct"]])
```

Keep the database and pins together. `sync()` with no IDs requests every default selection. Default TTL is 86,400 seconds. Use `max_age=0` to re-fetch. Each series commits independently. A failed refresh stops the batch and preserves earlier commits. No background jobs. Repeated identical normalized rows, raw fields and stable metadata reuse the latest version. Changed source metadata can create a version even when values match. The hash excludes retrieval clocks and bundled check evidence. History records local captures, never inferred publisher vintages. Original network files are outside the archive. Historical FX parameters and region-specific selections are outside default sync.

Read `versions` and `observations` in SQLite by version. For example, bind the returned version ID to `SELECT period, area, value FROM observations WHERE version=? ORDER BY position`. Use a trusted database. Pin every requested series or omit versions entirely for live panels. The compatibility flag for private snapshots stays separate.

City changes use 100 × (end / base − 1) by exact city for the selected months. Missing endpoints or a zero base produce a missing change. No summation, imputation, property matching or inflation adjustment. Inspect both source levels. January–November 2026 is the available window.

## Replay and compare versions

Save the JSON returned by `sync` with the archive. Version numbers belong to that database. Only the first command below needs network access on a new archive.

```sh
pins=$(qazdata sync local/kz.sqlite population inflation)
qazdata panel 2020 2025 population inflation --warehouse local/kz.sqlite --versions "$pins"
qazdata history local/kz.sqlite population
```

The same pair of options works for `housing-change` with pins for `housing.prices`, `housing.resale` and `housing.rent`. A missing version, incomplete mapping or conflicting `--snapshot` fails the request. Replay uses the KATO lookup saved with each labour series. Conflicting codes for one label require review.

To inspect the two latest versions after a subsequent refresh, use the following.

```python
from qazdatakit import Kazakhstan

with Kazakhstan(warehouse="local/kz.sqlite") as kz:
    history = kz.history("population")
    if len(history) >= 2:
        newer, older = history[:2]
        report = kz.revisions("population", older["version"], newer["version"])
        print(report["counts"], report["metadata_changed"])
        for row in report["rows"]:
            print(row["date"], row["change"], row["changed_fields"])
```

The CLI equivalent is `qazdata revisions local/kz.sqlite population BEFORE AFTER`. Replace both placeholders with increasing version numbers from history. The response includes source and retrieval evidence for both captures. Counts cover all differences. Page through rows with `--limit` (1–500) and `--offset`. Rows match by date and region or currency. Duplicate keys stop comparison. A changed raw string can leave the numeric value unchanged. A new FX day can replace every key. Local coverage, parser and metadata changes can all affect the report.

### Which values changed?

For keys present in both versions, inspect `value_change` on changed rows and `value_change_counts` for totals. Added and removed rows have a null classification. The comparison uses the normalized `value` field and preserves the full `changed_fields` list.

|Filter|Meaning|
|---|---|
|`filled`|A null became a finite number, including zero.|
|`cleared`|A finite number became null.|
|`revised`|Two finite numbers differ. Check units and methodology before interpreting the difference.|
|`unchanged`|A row changed while its numeric value stayed equal or both values were null. This includes raw text formatting changes.|
|`unclassified`|A value field is absent or contains an unsupported value such as a boolean.|

Use `value_change="revised"` in `kz.revisions`, `--value-change revised` in the CLI or `value_change` in MCP's `archive_revisions`. The filter applies before pagination. Counts and total reflect the filter across all pages. The shared key count always describes the entire overlap. These labels describe differences between captures and do not establish who changed the data.

From a checkout with private WDI files, run `python scripts/compare_wdi_snapshot.py local/kz.sqlite --all` to review the latest stored version of each integrated WDI series offline. The summary omits observation rows. It records version IDs, input fingerprints, changed periods, column type differences and publisher update dates. The top-level `counts` refers to datasets. The separate `value_change_counts` totals changed observations on shared keys across datasets. Inspect `unavailable` for missing or incompatible inputs.

Coverage is `full` when both inputs report complete histories and share every key, `partial` when some keys overlap without full coverage, and `none` when no keys overlap. Matching pandas types describe the reconstructed frames. They cannot establish the original publisher schema. A change in release date alone does not imply a change in values.

For an older private WDI page, run `python scripts/compare_wdi_snapshot.py local/kz.sqlite population VERSION` with its corresponding archive version number. This offline check compares only shared periods, reports both ranges and leaves the original captures in place. An empty intersection provides no evidence of agreement. Keep reports containing raw observations under `local/`.

## Reproduce

```python
from qazdatakit import Kazakhstan

with Kazakhstan() as kz:
    print(kz.search("недвижимость"))
    print(kz.describe("labor.regional_unemployment"))
    print(kz.get("finance.deposits", region="Алматы"))
    cities = kz.panel(["housing.prices", "housing.rent"], 2026, 2026, regional=True)
    jobs = kz.panel(["labor.employed", "labor.regional_unemployment"], 2024, 2025, regional=True)
    country = kz.panel(["trade.exports", "labor.employed", "energy.primary"], 2022, 2025)
```

```sh
python examples/research.py
qazdata search rainfall --include-discovered
qazdata fetch housing.rent --region Алматы
qazdata panel 2026 2026 housing.prices housing.rent --regional --output local/cities.parquet
python scripts/check_catalog.py
python scripts/hdx_catalog.py
```

Choose a new output path for each export. Research workflows cover current regional coverage, city ranking with equal ranks for ties, export value per person in current US dollars, GDP source inspection and application JSON plus Parquet. [MCP](mcp.md) covers the agent workflow. Use the data publisher's own methodology for official derived indicators.

## Alignment rules

* A national panel aligns annual labels, with explicit empty years. UN benchmarks are sparse. Source updates may differ or be unknown. Joining never divides, aggregates, imputes or changes currency. Compare compatible definitions only.
* Regional panels accept a single family. Housing includes 20 cities in January–November 2026. Labour covers 2001–2025. The legacy South Kazakhstan row may be blank. Restrict to one year and inspect availability before ranking. Keep the original for historical work. National totals are excluded from regional panels but returned by an unfiltered get on these datasets.
* Preserve raw region, date, cell value and sheet. Mixed raw types are encoded as JSON scalars for Parquet when necessary. Arrow preserves panel metadata in the tested pandas round trip. CSV carries columns only. Keep frame.attrs alongside CSV for provenance.
* Current KATO names support lookup only. No historical code validity is inferred. The separate Shymkent subregion is preserved in metadata for BNS 25160101. Review the 2015 standards change and 2018/2022 reforms. Labour estimates for the former southern region may overlap. Youth ages changed from 15–28 to 15–34 in 2023.
* Deposit balances are stocks on the first day. Housing prices are monthly city measures. Combining them automatically would imply comparability of dates and territories. Such requests are rejected.

## Atlas and checks

The baseline build requires private salary, population, KATO and CPI files plus saved WDI responses in .research/wb and .research/wdi. Those files are excluded from distributions. The original 21 extra WDI pages contain only the most recent 50 records of their vintage. The 24 new pages contain the full publisher history at capture. Live WDI uses pages of 100 with pagination checks.

```sh
python examples/atlas.py --refresh --output local/Atlas-100.html
npm install --prefix .research/browser --cache .research/npm playwright-core@1.66.1 --ignore-scripts --no-audit --no-fund
node scripts/atlas_chrome.cjs Atlas-100.html
```

Refresh adds reviewed regional releases, UN benchmarks, IMF and OWID via live requests for 84 national series in total. It leaves the original Atlas snapshot and WDI pages unchanged. The HTML embeds private data. Keep it local. Chrome checks use a temporary profile and 1366×850 and 390×850 CSS viewports. They require installed Chrome. The mobile viewport does not test a physical handset.

### Upgrade a legacy archive

After reviewing the original column types, run `qazdata upgrade PATH [DATASET]`
on an existing archive. Check the JSON count `rejected` even when the command
succeeds. A rejected version stays unchanged and other valid versions can
still be upgraded. Restore rejected versions from a trusted backup or fetch
a new capture. A new capture may differ from the original release.

### Spreadsheet exports

Choose a destination where both the data filename and its `.meta.json`
companion are unused. CSV export prefixes an apostrophe to text fields and
headers beginning with `=`, `+`, `-` or `@` after leading whitespace.
Numeric negatives stay numeric. XLSX preserves formula-like strings as
literal text. For the original text without CSV prefixes use JSON.

### Interpreting labour and exchange rate checks

`kz.check_consistency()` returns `compared`, `skipped` and `mismatches`.
Check coverage first. Zero comparisons means there is no evidence of
agreement. Each date and region present in any of the three series counts
once. Missing or non-finite inputs and nonpositive labour force counts
skip the comparison. Missing or duplicate keys raise a data error.
The default tolerance is 0.15 percentage points.

Exchange rate checks cover the entire selected feed before currency
filtering. Duplicate currencies and nonpositive or non-finite normalized
quotes fail the request. Valid rows retain the original quote and nominal.

### Network reuse

The default client reuses up to 16 response bodies for up to 900 seconds
within a 48 MB budget. Cache hits preserve the original retrieval time.
Publisher cache directives can shorten reuse. Use `Kazakhstan(ttl=0)`
to disable HTTP body reuse. A failed refresh raises an error even if
an expired copy existed. Health checks bypass the cache.

### Offline performance check

With private 2026 Atlas inputs and the 11 housing files saved by BNS file
ID in .research, run `python scripts/profile_housing.py`. The script uses
mock HTTP, measures traced Python allocations for a three-measure panel
and times 20 searches after loading the KATO names. It excludes network
latency, native memory and first-search costs. It prints aggregate metrics.

## Static catalog

Run `python scripts/build_catalog.py` from a checkout for local/hardening/site/index.html and catalog.json. This reuses dated verification evidence offline. Add `--check daily` for current quotes, weekly for monthly series, monthly for annual data or quarterly for frozen resources. Only metadata goes into the site. The dates refer to numeric coverage of the default selection. Read [freshness semantics](living.md) before comparing groups.

Cards show check time, last successful download and publisher update separately. A question mark indicates missing evidence. The generator only carries forward compatible metadata. CURRENT expires when the check is outside the polling window, in the future or missing a valid timezone. A static page reflects the last build.

If the numeric range shrinks at either end or a known source date moves backwards, the generator retains the previous coverage, sets UNKNOWN and returns a failing check. Look for `history_truncated`, `period_regression` or `publication_regression` in JSON. The next successful compatible check clears the alert. Current FX quotes move forward one feed at a time, so a later starting date is expected there. Changes inside the range require a persistent archive and revisions.
