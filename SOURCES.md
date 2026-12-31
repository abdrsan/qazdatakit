# Source catalog

The historical [registry](https://github.com/abdrsan/qazdatakit/blob/master/data/sources_registry.yaml) covers 26 URLs including two workbook snapshots checked offline. Six return verified data or reference records, 17 are discovery pages and one probe failed. Null means unknown, including rate limits. A single successful session gives no uptime guarantee. The runtime catalog exposes only parsed datasets.

|ID|Publisher and attribution|Meaning and limitations|
|---|---|---|
|regional_population|[Bureau of National Statistics of Kazakhstan, table 6584](https://stat.gov.kz/ru/industries/social-statistics/demography/dynamic-tables/)|Annual people. Select totals for all three secondary dimensions. National records 2000–2025 in this sample. Region coverage varies. Retain source period labels, avoid inferring exact census timing.|
|salary|[BNS 5676](https://stat.gov.kz/api/iblock/element/5676/file/ru/)|Annual columns of nominal mean monthly salary, KZT. National snapshot 2010–2025. Live access checked on 2026-12-27.|
|population_recast|[BNS 6584](https://stat.gov.kz/api/iblock/element/6584/file/ru/)|Start-of-year population, people, recast boundaries. National snapshot 2009–2026. Live access checked on 2026-12-27.|
|population|World Bank WDI [SP.POP.TOTL](https://data.worldbank.org/indicator/SP.POP.TOTL?locations=KZ)|National people, observed 1960–2025. Methodology differs from BNS.|
|inflation|World Bank WDI [FP.CPI.TOTL.ZG](https://data.worldbank.org/indicator/FP.CPI.TOTL.ZG?locations=KZ)|Annual consumer price change in %. 1960–1993 null in the snapshot, values from 1994.|
|exchange_rates|[National Bank of Kazakhstan technical services](https://nationalbank.kz/ru/news/tehnicheskie-resursy/7469)|RSS effective date or one archived day. Divide description by quant. The feed on 2026-12-26 returned 48 observations dated 2026-12-27.|

BNS [use conditions](https://stat.gov.kz/ru/description/) allow reuse with attribution. The [official classifier](https://stat.gov.kz/ru/classifiers/statistical/) KATO 11-2025 updated 2026-12-17 supplies 20 top-level codes. Reproduce with `python scripts/kato.py path/to/download.xlsx`. Treat this as a snapshot. BNS term IDs are separate. South Kazakhstan remains distinct from Turkistan, and regional boundaries have changed. No historical crosswalk or district coverage is implied.

[WDI API](https://datahelpdesk.worldbank.org/knowledgebase/articles/898599-indicator-api-queries) lastupdated was 2026-12-16 on both responses. [World Bank terms](https://www.worldbank.org/ext/en/legal/terms-conditions/datasets) default to CC BY 4.0 with additional terms and third-party exceptions. Retain indicator, year, attribution and transformation notes. Check indicator-specific rights. NBK XML identifies the National Bank as copyright holder. The [NBK policy](https://nationalbank.kz/ru/page/data-usage-terms) permits reuse of official statistics with credit. Verify RSS scope before redistribution. See [data rights](DATA_LICENSES.md).

[eGov developer access](https://data.egov.kz/profile/apikeylist) needs an API key. [Procurement services](https://ows.goszakup.gov.kz/help/) require a token. The procurement portal returned 503 and the service help host failed from this network. No authentication attempt. Exchange, budget and international portal HTML did not establish API rights.

Fixture provenance on 2026-12-26 follows registry IDs wb and cpi (complete returned pages), bns (three totals), nb and past (AUD, UZS and USD items, XML reserialized). No generated values. These are local contract samples. MIT applies only to original code.

## Atlas inputs · local snapshots only

Use original unmodified publisher copies under .research. Files are excluded from Git and the wheel. KATO is an additional offline reference dataset. District detail expands the existing BNS 6584 workbook.

|File|Contract|
|---|---|
|kato.xlsx|BNS KATO registry entry, sheet katonew1, 15,575 codes in edition 2026-12-17. Names include multiple administrative levels.|
|pop.xlsx|BNS population_recast 6584, sheet «по районам», 248 codes, 2009–2026. Nine measures by sex and settlement. Dash retained in raw and mapped to null.|
|salary.xlsx|BNS salary 5676, annual columns on «квартал», 2010–2025.|
|cpi|WDI FP.CPI.TOTL.ZG JSON, one page, country KAZ, source 2. Use the same response format as the inflation connector.|

Hashes identify the input bytes. Snapshot retrieval timestamps are unknown. Current codes do not prove historical equivalence. Use Atlas with a directory of trusted inputs. Fresh downloads may require contract review.

The [WDI comparison](docs/catalog.md#replay-and-compare-versions) pairs private pages with local archive versions by indicator, country, source and unit. Shared years alone support row comparisons when either capture is incomplete. Keep snapshot hashes, archive digests and publisher update dates with the result. The packaged live summaries describe earlier remote checks and are independent of this comparison.

## Runtime catalog · 2026-12-27

See [catalog](docs/catalog.md), [live checks](src/qazdatakit/live_checks.json) and [registry definitions](src/qazdatakit/catalog.py). The legacy YAML is a dated URL survey. Reproduce the current series checks with scripts/check_catalog.py.

- [BNS labour tables](https://stat.gov.kz/ru/industries/labor-and-income/stat-empt-unempl/dynamic-tables/) supply eight annual workbooks. Metadata gives people for counts, the displayed worksheet scale is thousands of people. Rates use percent. Read total columns only, retaining footnotes and edition dates.
- [BNS housing releases](https://stat.gov.kz/ru/industries/economy/prices/spreadsheets/?name=19521) supply sheet 2 of eleven files. Confirm the month against A1, scale against D2 and the sale, resale and equipped rent headers against row 3. Values in KZT/m². Links are in Dataset.releases.
- [NBK release](https://nationalbank.kz/ru/news/vklady-v-bankah-v-regionalnom-razreze-/rubrics/2587) and [workbook](https://nationalbank.kz/file/download/142996) cover 12 opening balances from January through December 2026. Total column in million tenge excludes nonresidents and current accounts.
- [UN Data Kazakhstan](https://data.un.org/legacy/en/iso/kz.html) supplies 2015 and 2020 plus a column headed 2025. Footnotes o and d indicate 2022 and 2024 respectively. Verify each note before accepting the year.
- [WDI queries](https://datahelpdesk.worldbank.org/knowledgebase/articles/898599-indicator-api-queries) use source 2 and KAZ. [HDX CKAN](https://data.humdata.org/api/3/action/package_search?fq=groups%3Akaz&rows=100) returned 125 entries across two pages. Retain 83 public single-country package summaries with listed resources after exclusions. No signed resource URLs are stored in the catalog.
- ILOSTAT and Comtrade detail pages returned HTTP 403 in this environment. eGov, procurement, IMF and WHO landing pages were reachable. No access bypass or token use. [FAOSTAT](https://www.fao.org/faostat/en/#data/QCL) remains a discovery lead. Keep publisher terms under review before redistribution.

## International annual sources · 2026-12-27

- [IMF DataMapper API](https://www.imf.org/external/datamapper/api/help) v2, World Economic Outlook October 2026. Select only KAZ from the values map and stop before the metadata projection year. Earlier periods may include estimates. Record description, release, date and units. [IMF terms](https://www.imf.org/en/About/copyright-and-terms) direct potential commercial users to request permission. Review attribution and permissions before distribution.
- [OWID Energy legacy data and codebook](https://github.com/owid/energy-data) aggregate third-party series. The SDK checks title and unit at fetch time and exposes methodology and upstream credits. [Reuse guidance](https://ourworldindata.org/faqs) requires checking underlying rights. No blanket commercial clearance. Test cases use abbreviated schema checks and selected 2025 values from the checked endpoints.
- The [runtime registry](src/qazdatakit/indicators.py) lists the codes, units, trilingual titles and observed spans. Run `python scripts/catalog_drift.py` for title and unit changes, missing fields and unreviewed candidates. A matching codebook alone does not establish Kazakhstan coverage.
