# Architecture

The Python SDK is the single execution path. CLI and MCP call Kazakhstan.get and share output.result. A Pydantic catalog separates runnable definitions from the broader YAML research registry. The latter never directs network requests.

1. Validate dataset ID and filters before I/O. Only fixed URLs are constructed.
2. Transport streams HTTPX responses, limits decoded size to 24 MB and follows up to three same-host HTTPS redirects. Retry transient HTTP and network failures with bounded backoff. Long or non-numeric Retry-After values stop the request. Cache up to 16 response bodies by URL per client with monotonic expiry. Reuse preserves retrieval timestamps.
3. Connectors check publisher identity fields where available, WDI pagination (20 pages maximum), FX date and nominal, and BNS total dimensions. Parse XML with defusedxml. Reject malformed required fields. Source additions outside consumed fields are currently ignored.
4. Normalize typed values and retain original fields. Apply year and region selections locally. The BNS download covers the full table on a cold cache. Metadata travels via pandas attrs. Explicit sync persists default selections in a local SQLite archive. No background polling.
5. Validation emits a Pydantic report without mutation. Health bypasses cache and reports fetch_failed, contract_failed or ok. An ok contract can contain flagged records. Elapsed time includes network, parsing and validation. No historical score.
6. Optional code paths handle Excel, Parquet, Polars conversion and stdio MCP. JSON responses include the selection report before pagination. MCP responses have a 1 MB UTF-8 JSON cap after pagination, including metadata and quality fields. Export serializes in memory and creates a new path exclusively.

Small modules replace empty package hierarchies for caching, monitoring, validation and metadata. Split on a second implementation or a separate lifecycle. Do not share mutable clients between concurrent jobs. See [data quality policy](DATA_QUALITY_POLICY.md).

The international adapter checks WEO identity, cutoff and country, and checks OWID variables against a separate codebook. The CSV decoder caches one parsed Kazakhstan subset by content. Catalog search scans local definitions. Benchmark indexing before expanding to thousands. The 16-body HTTP cache and repeated workbook parsing are potential bottlenecks. No cross-process request coordination or hosted tenancy controls are provided.

For coverage reports count 18 source products. WDI, UN profile, WEO and OWID each count once. BNS provides 12 products (two population representations with different coverage, salary, eight labour books and one monthly housing family). NBK provides FX and deposits. Selecting a date or city adds no product. Counting unique default data URLs instead gives 83 including the 11 housing months and excluding auxiliary codebooks.

The per-client HTTP body cache uses least-recently-used eviction at 16
entries or 48,000,000 decoded bytes. The byte budget excludes in-flight
buffers, parser caches and data frames. Only complete HTTP 200 responses
are accepted. The client TTL is capped by max-age minus Age when supplied.
No-cache and no-store bypass body reuse. This is a local reuse policy,
without conditional revalidation or full HTTP freshness calculations.

Housing measures share a per-client table of up to 25 rows by four columns
per release month. Reuse requires matching workbook bytes by SHA-256.
The HTTP layer still determines when to fetch. The parser rechecks the
month, columns, units and city coverage for each measure and builds new
observations. Closing the client clears the tables. Atlas builds normalized
name pairs lazily for its fixed KATO snapshot and retains the source order.

## Network and selection boundaries

A synchronous client shares a monotonic deadline across nested operations.
A bounded wait on a daemon worker covers blocking DNS and response delivery.
Only the caller publishes a body or retrieval time. Pending timed-out requests
are tracked per URL and limited to four per client. Each grouped health run
starts cold and remembers failed URLs only until the batch ends. Never share a
client across jobs.

Panel reads use a shallow client copy sharing transport and storage. They
defer known-issue checks until alignment. This keeps strict selection and
flag positions consistent between live and pinned versions. Historical
quality flags do not enter new archive payloads. Parquet metadata identifies
the mixed raw columns encoded as JSON scalars.
