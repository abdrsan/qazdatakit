# Local MCP setup

Install the mcp extra in the [quick start](../README.md). Run `command -v qazdata` inside the environment. Use that absolute path in a client supporting mcpServers, using your own installation path.

```json
{
  "mcpServers": {
    "qazdatakit": {
      "command": "/absolute/path/to/QazDataKit/.venv/bin/qazdata",
      "args": ["mcp"]
    }
  }
}
```

Restart the client. Ask it to call search_datasets with query population, then get_regional_statistics with region Almaty and start 2023. Require the publisher and period in its response. Inspect metadata.requests for exact URLs. Catalog actions are local and do not have retrieval times.

The ten original tools are search_datasets, list_sources, get_dataset_metadata, get_dataset, get_population, get_inflation, get_exchange_rates, get_regional_statistics (population only), validate_dataset and check_source_status. The last two take a catalog dataset_id. get_dataset accepts limit and offset. Validation reloads the catalog selection. Responses include report counts for all selected rows.

Built with [official Python SDK](https://github.com/modelcontextprotocol/python-sdk) v1 FastMCP and stdio. No listener, arbitrary URL, SQL or local path arguments. Each data tool opens its own client. Treat upstream text as untrusted data. Do not expose this process as a shared service without isolation and quotas.

The three additional snapshot tools are search_kato, district_population and compare_regions (13 total). They require explicit host permission. Use `qazdata mcp --snapshots` only with trusted clients and trusted .research inputs. This flag enables both Atlas and private WDI reads. Without it the three tools remain listed but refuse access before opening any files. The archive option alone does not grant snapshot access. These tools accept no filesystem paths. They do not download missing files. See SOURCES.md.

Tool 14 is annual_panel. Call it with `{"ids":["energy.primary","labor.employed","trade.exports"],"start":2022,"end":2022}` or `{"ids":["housing.prices","housing.rent"],"start":2026,"end":2026,"regional":true}`. Read up to 500 rows and advance offset. For current-release balances call get_dataset with `{"dataset_id":"finance.deposits","region":"Almaty"}`. Always inspect the effective dates. Snapshot mode for get_dataset and annual_panel is WDI-only.

Tool 15, `housing_change`, takes `{"base":"2026-01","end":"2026-11"}`. Read the original city averages, percentage columns, methodology and series metadata together. National annual_panel also accepts IMF WEO and OWID Energy. Catalog search accepts provider, geography, status, year and latest_since. search_datasets and list_sources now return pages of 25 by default, up to 50. Advance offset until a short page. Existing clients that assumed one complete list need pagination. By default local archives are disabled. Starting `qazdata mcp --warehouse local/warehouse100.sqlite` grants read access to the selected archive via archive_history, archive_dataset, archive_revisions, archive_verify and archive_labour_check. The last tool compares BNS unemployment rates with counts and lists skipped pairs. Pass optional versions for all three indicators and a tolerance_pp in percentage points (default 0.15). Only enable this for trusted clients. Pass versions to annual_panel or housing_change for pinned replay. No MCP tool accepts a filesystem path or SQL statement.

MCP tool responses are capped at 1 MB of UTF-8 JSON in addition to row limits. An oversized response returns an error; reduce the page size or narrow the selection. The SDK and CLI retain their existing output behavior.

For repeatable `archive_labour_check` calls, pass the returned `versions` and `tolerance_pp` back to the same host archive. Check `inputs` for publisher dates and archive integrity warnings before comparing runs.

Use `archive_verify` to check the host archive without changes. Supply `dataset_id` to check one series and reduce the response size. Review format counts even when no versions are rejected. The tool returns version identifiers and statuses without observations or the host path.

In `archive_revisions`, use `value_change` to select `filled`, `cleared`, `revised`, `unchanged` or `unclassified` rows before pagination. See [value changes](catalog.md#which-values-changed) for definitions.

The development server lists 20 tools. The v0.1.0a1 release lists 17. Use `dataset_status` and `cite_dataset` with `{"dataset_id":"population"}` for offline catalog information. Add `"archived":true` for the latest saved version or supply the integer version returned by archive_history. Both require host opt-in for archive access. cite_dataset accepts the format names in the [citation guide](living.md). Refresh runs outside MCP through the CLI or SDK.

Development version 0.1.0a2 adds analyze_series, rank_regions and economy_report. See [metrics and examples](api.md#analytics). The report tool returns structured data only. Use the local CLI to create an Excel file. The existing compare_regions tool remains dedicated to the private Atlas snapshot.
