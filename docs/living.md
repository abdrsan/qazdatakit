# Refresh, replay and citation

Install from the [checkout](../README.md). Start with a private writable directory. The first refresh connects to publishers. Later runs reuse validated captures until due.

```sh
qazdata refresh study.sqlite population inflation --manifest first.json
qazdata status population --warehouse study.sqlite
qazdata history study.sqlite population
qazdata cite population --warehouse study.sqlite --format apa
qazdata verify study.sqlite
```

Choose a new manifest filename for each run. Keep the directory private. The CLI checks for conflicting archive paths, existing files and hard-link support before contacting publishers. It stages the JSON on the destination filesystem, flushes it to disk and creates the final name without replacing any file. On POSIX the manifest is owner-only. On Windows use a directory with restricted access. If the filesystem lacks hard links, select a different destination or omit `--manifest` and capture stdout.

If saving fails after refresh, the CLI still prints the complete refresh result to stdout and reports the file error on stderr. Check history before repeating a network request. A failed series returns exit code 1 with its own diagnostics. A usage or file error returns 2. Archive commits are independent of manifest writing. Verify the action before using the data.

```python
from qazdatakit import Kazakhstan

with Kazakhstan(warehouse="study.sqlite") as kz:
    item = kz.refresh(["population"])["population"]
    if item["action"] == "failed":
        raise RuntimeError(item["error"])
    version = item["dataset_version"]
    frame = kz.local("population", version)
    print(item["freshness_status"], item["quality_warnings"])
    print(kz.cite("population", version, format="bibtex"))
    versions = kz.history("population")
    if len(versions) > 1:
        print(kz.revisions("population", versions[1]["version"], version))
```

For replication keep the database, manifest, analysis, software version and lockfile together. Use the recorded version with local and cite, compare the checksum and checksum format before analysis. Numeric IDs are local to one database. SHA-256 v2 covers stable metadata, records and column types. Retrieval times and mutable quality annotations are excluded. Sums detect unintended changes and provide no publisher authentication. Legacy v1 omits types. No remote backup or retention guarantee exists.

## Freshness policy

Run refresh from your scheduler. Poll daily for FX, weekly for monthly indicators, every 30 days for annual and benchmark series, every 90 days for frozen availability. These are client policies. Observation frequency is a proxy where no publication calendar is verified. Unknown publication dates and next releases stay null. The last successful download, check, original capture and publisher date can differ. Use force for a due check regardless of age. Single-request resources may return HTTP 304 via ETag or Last-Modified. Multi-request selections require complete retrieval. No unverified incremental endpoints are used.

|Status|Meaning|
|---|---|
|CURRENT|Recently checked with a numeric latest period and no stale group. Review warnings separately.|
|UNKNOWN|Insufficient evidence, expired check, rejected update or incomplete latest value|
|STALE|A numeric series or group exceeds 7 days for daily, 92 for monthly or 730 for annual data|
|HISTORICAL|Frozen OWID legacy compilation|
|SOURCE_UNAVAILABLE|Last fetch failed. Check saved capture time before offline use.|
|UPDATE_AVAILABLE|A newer version already exists in this archive for a pinned capture|

A successful check can still report stale data. Group boundaries, historical regions and irregular benchmarks warrant manual review. KI-001 remains attached to affected BNS observations. Automatic refresh rejects disappearing keys, regressing periods and incompatible schemas before replacing a capture. Review intentional deletions before manual sync. Historical changes including cleared values appear in revisions. Schedule a single writer per database. The hosted monitor uses a temporary database and compares public metadata only. Keep a persistent private archive to detect revisions to individual values.

## Citation guide

Pass a saved version to cite or use the latest verified local version. Without a capture the output explicitly describes catalog metadata accessed today. Formats are text, apa, bibtex, json and csl-json. Cite the provider, original upstream credits, coverage, terms, transformations and observation period. Add your own filters and derived calculations. The APA template uses an undated reference when no publication date is established. Terms links require review under the [data policy](../DATA_LICENSES.md). A public metadata permalink is null pending publication. Cite software separately via [CITATION.cff](../CITATION.cff). No DOI has been assigned.

## Catalog changes and concurrent writers

A saved citation keeps the capture's original URL, terms and limitations. The warning `catalog_definition_changed` means the current catalog differs. A change to the URL, title, terms or notes triggers a full fetch even inside the polling interval. A change to geography, unit, source, frequency or indicator blocks automatic replacement. Review the new definition and use a separate archive if it describes a different series.

If another writer saves a version during your request, the delayed write fails with `Archive changed during refresh`. Read status and history again before retrying. This also protects two simultaneous first downloads.

### Why can a recent series be stale?

In development version 0.1.0a2, status and refresh expose `latest_period_stale` for the newest numeric observation in the whole selection. Null means age was not assessed. The `stale_groups` map lists affected regions or currencies and their last numeric periods. A historical territory can stop reporting while other regions continue. In that case the overall status can be STALE even when the latest period is recent. Check boundary definitions before comparing or combining regions.
