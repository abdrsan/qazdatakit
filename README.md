# QazDataKit

![Python](https://img.shields.io/badge/Python-3.11%2B-176a78) ![Stage](https://img.shields.io/badge/stage-public_alpha-d59620) ![Code](https://img.shields.io/badge/code-MIT-176a78)

Find Kazakhstan data, compare cities and replay an analysis from a local archive. QazDataKit brings 100 series from six distributors to Python, the terminal and MCP. Inspect the original quote, unit, effective period and source request alongside each result.

[Русский](README.ru.md) · [Қазақша](docs/kk.md) · [API and FAQ](docs/api.md) · [Sources](SOURCES.md) · [MCP](docs/mcp.md) · [Contribute](CONTRIBUTING.md)

OWID Energy uses a frozen historical release. Check the last year per series and review [data reuse terms](DATA_LICENSES.md) before sharing results.

**Public Alpha — experimental software, not yet recommended for production use.**

Source availability and publication delays vary. A successful check can return old observations. KI-001 flags a discrepancy between the BNS national unemployment rate for 2019 and the underlying counts. Review [known issues](KNOWN_ISSUES.md) before analysis.

## Choose a version

|Version|What you get|
|---|---|
|[v0.1.0a1](https://github.com/abdrsan/qazdatakit/releases/tag/v0.1.0a1) · published pre-release|Search, fetch, refresh, archive replay, citations, exports and 17 default MCP tools.|
|[0.1.0a2](#development-preview) · development branch|Also includes seven metrics, regional rankings, Excel reports and 20 default MCP tools in total.|

Check either installation with `python -c "import qazdatakit as q; print(q.__version__)"`. Use one environment per version. For reproducibility, replace `master` in a development install with the full commit hash. The branch can change without a version bump.

## Quick start

After [installation](#install), run `qazdata refresh study.sqlite population --manifest first.json`. Inspect `qazdata status population --warehouse study.sqlite` for numeric coverage and warnings. Use `qazdata cite population --warehouse study.sqlite --format apa` to credit the provider. Keep the SQLite file with your analysis.

[Catalog](docs/catalog.md) · [Refresh, versioning and citations](docs/living.md) · [Release notes](RELEASE_NOTES.md)

## Install

Use Git and Python 3.11–3.14 in a fresh virtual environment. This command installs the first public alpha from its Git tag.

```sh
python -m pip install "qazdatakit[export,mcp] @ git+https://github.com/abdrsan/qazdatakit.git@v0.1.0a1"
qazdata search population
```

From this checkout (development): use Python 3.11+ from the repository root.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[export,mcp]'
python examples/first.py
```

With uv, use `uv sync --locked --all-extras` and activate the environment. Core-only installation is `python -m pip install -e .`. Public data requests require internet access. These connectors use no API keys.

For data with `date` and `value`, the validation report includes a `freshness` map keyed by currency or, when absent, region. Each entry shows the latest valid period, the latest period with a finite value and whether that observation is stale. Historical selections skip automatic age checks. A null `stale` means the age was not assessed. Check `issues.stale_groups` even when the overall `stale` is false. The `groups_without_values` count covers groups with valid dates but no finite observations.

Inspect `report.period_gaps` for missing years or months between finite observations. Regional and national panels expose gaps under each indicator in `series_freshness`. Pass `require_continuous=True` to validation to count these periods as issues.

Check `report.missing_latest_groups` for regions or currencies without a finite value in the latest selected period. Regional panels list them under each indicator in `series_freshness`. Use `kz.validate(frame, require_latest_groups=True)` when all selected groups should report together. Historical boundaries can make this requirement inappropriate.

For wide panels, inspect `kz.validate(panel).series_freshness` by indicator ID. The latest panel date can extend beyond an indicator’s last finite value. In that case the report flags `latest_without_value.<id>`. Panels use selected date ranges, so pass `max_age_days` to check age and flag `stale_period.<id>`. For a regional panel, inspect each indicator’s `regions` map for individual dates and age checks.

Known publisher data defects are flagged, never edited — see [KNOWN_ISSUES.md](KNOWN_ISSUES.md) and the `strict`/`warn`/`raw` quality modes in [DATA_QUALITY_POLICY.md](DATA_QUALITY_POLICY.md). Report vulnerabilities privately per [SECURITY.md](SECURITY.md).

## Explore the catalog offline

Python 3.11–3.14 are the CI targets. Search works without credentials or a network connection.

```python
from qazdatakit import Kazakhstan

for dataset in Kazakhstan.search("population"):
    print(dataset.id, dataset.source)
```

The CLI equivalent is `qazdata search population`. The next example contacts the National Bank only.

## Inspect an exchange rate

```python
from qazdatakit import Kazakhstan

with Kazakhstan() as kz:
    fx = kz.finance.exchange_rates(on="2024-01-15", currency="UZS")
    print(fx[["date", "raw_value", "nominal", "value"]])
    print(fx.attrs["requests"])
    print(kz.validate(fx).model_dump())
```

The archived [National Bank quote](https://nationalbank.kz/rss/get_rates.cfm?fdate=15.01.2024) was 3.66 tenge per 100 UZS. The normalized value is 0.0366 tenge per UZS. Always check the feed date. City and oblast use distinct labels. BNS and World Bank series have different definitions.

## Reproduce a national panel

This example needs network access for the initial sync.

```python
from qazdatakit import Kazakhstan

with Kazakhstan(warehouse="local/kz.sqlite") as kz:
    print(kz.search("долг", provider="IMF", year=2024))
    ids = ["finance.government_debt", "economy.gdp_growth", "energy.electricity_generation"]
    versions = kz.sync(ids)
    print(kz.panel(ids, 2023, 2025, versions=versions))
    print(kz.history(ids[0]))
```

Save the version mapping with your analysis. Passing it to `panel` reads only the local database. `get` keeps its existing network behavior. See [how to replay a panel and compare revisions](docs/catalog.md#replay-and-compare-versions).

## Compare cities with live BNS data

This optional step needs `stat.gov.kz`. If DNS fails, the catalog and previously archived versions remain available.

```python
from qazdatakit import Kazakhstan

with Kazakhstan() as kz:
    cities = kz.housing_change("2026-01", "2026-11")
    print(cities[["region", "housing.prices_pct", "housing.resale_pct", "housing.rent_pct"]])
```

For Almaty, BNS average rent rose from 5,976 to 6,226 KZT/m² between January and November 2026 (+4.18%). These city averages can change with the mix of properties. The figures describe nominal prices and cannot establish an investment return.

## Terminal

Use `qazdata revisions local/kz.sqlite population BEFORE AFTER --value-change revised` to list changes to previously numeric observations. Replace BEFORE and AFTER with increasing version numbers from history. Use `filled` for newly available numbers.

Check an existing archive with `qazdata verify local/kz.sqlite` or append a dataset ID to limit the scan. The check rejects legacy type conversions that alter recorded values. Review the [format counts](docs/api.md#how-do-i-check-an-archive-without-changing-it) before replaying old data.

To review BNS labour data offline, use `qazdata labour-check local/kz.sqlite` after archiving all three [labour inputs](docs/api.md#why-were-unemployment-comparisons-skipped). The report lists the year, region and affected series for every skipped comparison.

Save the labour report’s `versions` and `tolerance_pp` to [repeat the comparison](docs/api.md#how-do-i-repeat-a-labour-comparison-after-an-archive-refresh) against the same archive after a refresh.

For automated checks, run `qazdata validate population.csv --require-metadata --fail-on-issues` after export. Keep the adjacent `population.csv.meta.json`. Exit codes are 0 for a clean report, 1 for reported issues and 2 for an input or metadata error.

For desktop Excel, use `qazdata export population --format xlsx`. Opening a UTF-8 CSV directly can garble Cyrillic or combine columns under some regional settings.

```sh
qazdata sources
qazdata search population
qazdata search борышы --provider IMF --latest-since 2025
qazdata sync local/kz.sqlite finance.current_account
qazdata history local/kz.sqlite finance.current_account
qazdata local local/kz.sqlite finance.current_account --limit 3
qazdata info inflation
qazdata fetch exchange_rates --on 2024-01-15 --currency UZS
qazdata export population --format csv
qazdata validate population.csv
qazdata export inflation --format parquet
# Optional live BNS and multi-provider checks
qazdata housing-change 2026-01 2026-11
qazdata fetch regional_population --region 'Алматы облысы' --start 2020
qazdata health
qazdata mcp
```

The last command waits for an MCP client. Reports flag issues without modifying data. Inspect missing CPI observations before modeling. [Notebook](notebooks/population.ipynb) · [Known issues](KNOWN_ISSUES.md)

Independent software. MIT covers original code. See [source terms and attribution](SOURCES.md) before reusing data.

See the [Kazakhstan Data Catalog](docs/catalog.md) for joint analysis, evidence, private Atlas refresh and verified examples.

The MCP server refuses private Atlas and WDI reads unless started with
`--snapshots`. Only enable this option for a trusted host. A full `qazdata health`
reports failures per dataset, including any unreachable shared resources.
See [network budgets](docs/api.md#network-budgets-and-grouped-health).

## Regional atlas · private snapshot mode

From the checkout with the private files described in the [catalog](docs/catalog.md), run the following. No network calls are made. The HTML includes the data and must stay private pending review.

```sh
qazdata places "Абайский район"
qazdata places "Алматы" --region "Алматы облысы"
qazdata district 751410000 2024 2026
qazdata compare 2024 2025
python examples/atlas.py
```

Open local/QazDataKit-Data.html in a browser. The generator refuses to overwrite an existing report. To choose a new file call build from examples.atlas with an Atlas instance and a new pathlib.Path.

```python
from qazdatakit import Atlas

atlas = Atlas(".research")
print(atlas.search("Абайский район")["total"])
print(atlas.compare(2024, 2025)["rows"][:3])
print(atlas.district("751410000", 2024, 2026)["growth_pct"])
```

The salary adjustment compounds annual national CPI from start + 1 through end. It cannot measure local living costs. Salary is the annual mean monthly nominal amount. Population compares January 1 endpoints. Check the 2018 and 2022 regional reforms and district boundary changes. Counts include both parent territories and parts. Never add all rows together.

## Development preview

Install 0.1.0a2 directly from GitHub with Git and Python 3.11–3.14. The workbook shows the last numeric year per indicator, two trend charts, annual values, sources and quality checks. Keep it and its metadata file private. See [formulas, ranking rules and Python examples](docs/api.md#analytics).

```sh
python -m pip install --upgrade "qazdatakit[export,mcp] @ git+https://github.com/abdrsan/qazdatakit.git@master"
qazdata --version
qazdata analyze population yoy --latest 5
qazdata analyze inflation pp
qazdata compare-regions 2025 labor.employed labor.regional_unemployment --region Astana --region Almaty
qazdata report economy --output economy.xlsx
```
