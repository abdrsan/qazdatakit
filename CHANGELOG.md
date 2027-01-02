# Changelog

## Unreleased · 0.1.0a2

- Explain stale status with the latest period assessment and affected groups in status and refresh.
- Filter calculated results by year and latest periods, keeping earlier reference data for growth and moving averages.
- Add CLI version reporting, usage hints and workbook destination checks before downloads.
- Add exact-calendar metrics, regional rankings and an annual WDI workbook. MCP returns read-only report data.

## 0.1.0a1 · 2027-01-02 · Public Alpha

- Isolate live catalog test deadlines by publisher and pin pre-release installation to a public commit.

- Add bilingual alpha installation instructions and public-only CI, health and security checks.

- Check manifest destinations before refresh. Publish complete JSON without overwriting existing files and preserve CLI results on late write failures.

- Protect catalog coverage against truncated history and older publisher revisions. Show separate check, download and publisher dates and invalidate unsupported freshness claims.

- Reject delayed writes after a concurrent revision. Preserve original citation metadata and recheck changed catalog entries before reusing a capture.

- Refresh due captures with conditional requests, reject incomplete updates and report freshness and revisions per dataset.
- Cite local captures in five formats through the SDK, CLI and MCP. Build a searchable metadata-only static catalog.

- Classify changes to shared observations and filter archived revisions by value transition in the SDK, CLI and MCP.
- Add offline WDI batch review with coverage, type differences and separate release and value changes.

- Reject legacy archive types that would change stored values during verification, replay or migration.
- Add read-only archive verification by dataset or across all versions through the SDK, CLI and host-enabled MCP tools.
- Include the selected versions, source metadata and archive integrity notices in labour comparison reports.
- Explain skipped unemployment comparisons by year, region and dataset. Reject boolean observations in the calculation. Add read-only archive diagnostics to CLI and MCP.
- Identify internal gaps in annual and monthly observations by group and panel indicator. Add optional continuity checks to the SDK and CLI.
- Report regions and currencies missing the latest period and let users require full group coverage in the SDK and CLI.
- Add independent CSV validation options to require matching metadata and return a failing exit code for quality issues.
- Parse the OWID CSV incrementally and scope parsed data to the client HTTP cache. Release cached responses when closing the client.
- Keep KATO codes and original FX text intact on CSV revalidation. Require integer pagination arguments in MCP tools.
- Include a regional freshness breakdown for each regional panel indicator.
- Show each panel indicator’s latest finite observation and support explicit age checks.
- Report freshness by currency or region and flag stale groups even when another group is current.
- Apply the MCP size limit to the validation report without serializing unused data rows.
- Flag boolean observations as invalid numbers and exclude them from freshness and change checks.
- Recheck per-series values and BNS warnings when validating panel CSV exports with matching metadata.
- Keep valid years and their quality warnings when another CSV row has a missing date.
- Preserve multilingual CLI JSON when redirecting output through legacy Windows code pages.
- Preserve literal spreadsheet error labels and reject oversized XLSX text before writing.
- Validate CSV sidecars, panel keys and measures, refresh sliced warnings, and align consistency diagnostics.
- Use the official frozen OWID legacy CSV and workbook metadata. Preserve BNS revisions, clarify WDI bounds and accept housing city aliases.

- Require `qazdata mcp --snapshots` for Atlas tools as well as WDI snapshots.
- Apply quality flags after panel alignment, validate strict sync reuse and discard stale flags in raw mode.
- Preserve mixed raw dates and values in Parquet with column-level decoding metadata.
- Reject non-integer year bounds and noncanonical dates. Bound network waits and report shared failures through health_all.
- Check wheel payloads against the current sources during release verification.

- Reuse unchanged housing worksheet cells across measures and normalized KATO names across Atlas searches.
- Bound HTTP cache bytes, respect publisher reuse limits and reject partial responses and repeated redirect loops.
- Report labour comparison coverage, handle rounding at the tolerance boundary and reject duplicate or invalid exchange rates.
- Preserve existing export metadata and write formula-like text safely in CSV and XLSX exports.
- Add search-only OWID coal, gas and oil production candidates. Reject ambiguous OWID codebook columns and malformed variable rows.
- Prevent upgrade from creating missing archives and count invalid metadata and type maps as rejected versions.
- Make hosted CI manual and provide local offline checks for the release archives.
- Package the notebook and code of conduct. Link repository-only resources to GitHub.

- Start with offline catalog search in all three quick starts. Include user guides in the sdist.
- Isolate MCP tests by interpreter and allow manual CI selection of BNS and other providers.

- Fail CI on dependency audit or secret scanner errors. Close SQLite connections in the legacy migration test.

- Added a data-quality layer: machine-readable known-issue registry
  (`known_issues.json`, KI-001…KI-005 publisher defects), `apply_flags` with
  `strict`/`warn`/`raw` quality modes on the SDK and CLI, and
  `labour_consistency` cross-checks of published rates against
  unemployed/labour-force counts. Publisher values are never overwritten.
- Warehouse digest format v2 now covers column dtypes alongside values and
  stable metadata; legacy v1 archives load with an explicit `v1-legacy`
  marker and `qazdata upgrade` re-signs after re-verification.
- Replaced captured NBK/BNS test fixtures with synthetic contract samples
  (unconfirmed redistribution terms); added `tests/fixtures/README.md`,
  DATA_LICENSES.md, THIRD_PARTY_NOTICES.md and ATTRIBUTION.md.
- Expanded SECURITY.md with the trust-boundary threat model and
  KNOWN_ISSUES.md/DATA_QUALITY_POLICY.md documentation.
- Fixed `pytest` run from the repo root (testpaths), selective cache
  invalidation, business `ValueError`s no longer mislabelled as fetch
  errors, CSV export escaping, User-Agent product name, and keyboard
  scrolling in the Atlas page.

- Added BNS regional totals, World Bank population and CPI, and current and historical National Bank exchange rates.
- Added trilingual labels, KATO snapshot, quality reports, local caching, health checks and four export formats.
- Added JSON CLI, optional stdio MCP, offline contracts, opt-in live tests and a population notebook.
- Corrected same-host BNS redirects and historical freshness checks during alpha testing.

- Report latest_value_period and latest_without_value across SDK, CLI and MCP. Correct start-of-year and numeric checks for population_recast.
- Added offline Atlas, bilingual KATO search, nine district population measures, national CPI-adjusted regional comparisons, three CLI and MCP operations and a private HTML/CSV explorer.
- Expanded the current checkout from 27 to 69 live-tested IDs. Added trade, sector, social, environmental and labour indicators, city housing history, deposit balances and sparse UN benchmarks.
- Added HDX metadata discovery, annual and regional panels in Python, CLI and MCP, traceable Parquet exports, regional and city history in Atlas and Chrome checks.
- Added IMF WEO history and OWID Energy with metadata drift checks, 31 national series, private Atlas refresh and multilingual catalog filters.
- Added opt-in SQLite version history, pinned panel replay, CLI sync/history/local and city housing changes via Python, CLI and MCP. MCP catalog lists now require pagination after 25 entries by default.
- Added archive comparisons with changed fields, original rows and capture metadata. CLI and opt-in MCP replay use explicit versions. Reads verify record digests and preserve saved labour geography.
- Added offline comparison of overlapping WDI years, duplicate worksheet checks for live and private inputs, and a separate live test selection for BNS outages.
- Capped MCP tool responses at 1 MB of serialized JSON, including single oversized rows, with a clear paging error.
