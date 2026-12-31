# Data quality policy

## Principles

1. **Never silently fix publisher data.** Values are transported as published
   (`raw_value`/`raw_region`/`raw_date` are always preserved); defects are
   flagged, quarantined or rejected — depending on the quality mode — never
   edited in place.
2. **Provenance is part of the data.** Every frame carries `requests`
   (publisher URLs), `source_updated` (publisher revision), `retrieved_at`,
   and normalized-vs-raw fields.
3. **Independent checks.** A row is not "verified" because it parsed: it must
   also pass the contract checks below and, where applicable, cross-series
   checks.

## Pipeline

### 1. Contract checks (per connector)

Schema/shape validation at parse time: required columns, units, quant
divisors, period labels. Malformed publisher responses raise `FetchError`/
`DataError` — they never degrade to partial frames.

### 2. Validation report (`validate()`)

`Report` (rows/issues/latest/stale/ok/latest_value_period) checks duplicates,
missing values, unknown regions, numeric/positivity/fractional sanity, date
validity and staleness (730 d annual / 92 d monthly / 7 d other).

### 3. Cross-series consistency (`quality.labour_consistency`)

Where a rate is published alongside its numerator and denominator
(unemployed/labour force → unemployment rate), the published rate is compared
to `u/f·100` with a configurable tolerance (default 0.15 pp — wide enough for
publisher rounding, narrow enough to catch the observed +1.25 pp defects).

The SDK report lists one entry in `skipped_details` per skipped date and region. Its `reasons` map identifies every affected dataset. Codes are `missing_row` (no matching key), `missing_value` (null), `invalid_number` (including boolean values), `non_finite` (infinity) and `non_positive` (labour force at or below zero). Several reasons can apply to one pair. The comparison covers keys present in at least one series. An absent observation alone does not establish a publisher error or explain a boundary change.

### 4. Known-issue registry (`known_issues.json`)

Confirmed publisher defects are registered with: id, dataset, date, region,
publisher_value, derived value, official alternative (when known), reason,
verification source, severity, discovery date and provenance. The registry is
shipped with the package and applied by `apply_flags()`.

### 5. Quality modes

- `strict` — raise `DataError` when a known-defect row is in the selection.
- `warn` (default) — attach `df.attrs['quality_flags']`.
- `raw` — return publisher data untouched.

For panels, the selected years and territories determine the flags. The
top-level report covers all aligned rows before pagination. Flags in
`attrs["series"]` and `attrs["quality_flags"]` use zero-based positions in
that panel. Archive reads recompute flags using the current registry after
integrity verification. A strict sync checks reused versions too. Raw mode
clears old annotations without editing publisher fields.

### 6. Warehouse integrity

Archived versions carry a sha256 digest over canonical values **and** column
dtypes (format v2). Legacy v1 archives load with an explicit
`v1-legacy` marker and an upgrade path (`qazdata upgrade`). This is
tamper-evidence for local storage, **not** proof of publisher authenticity.

## Adding a known issue

1. Confirm against the publisher artifact (cell-level check) and at least one
   independent reference when possible.
2. Register it in `known_issues.json` (all fields above).
3. Add a regression test pinning the row.
4. Draft a publisher inquiry under `docs/`; do not send without owner sign-off.
