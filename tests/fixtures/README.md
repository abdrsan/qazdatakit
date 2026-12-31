# Test fixtures

All fixtures are contract samples, not published datasets.

- `nb`, `past` — **synthetic** XML in the shape of the NBK RSS/archive feeds. Currency codes are ISO public identifiers; all rates are invented. Real captures are not redistributed because NBK redistribution terms are unconfirmed (see DATA_LICENSES.md).
- `bns` — **synthetic** JSON in the shape of the BNS regional_population response. Region names and term IDs are public identifiers; all period values are invented (`1_000_000 + (year-2000)*37_777 + index*111_111`).
- `wb`, `cpi` — synthetic World Bank WDI responses using public indicator IDs and labels. Population is `10_000_000 + 10_000 * (year - 1960)`. Inflation is null before 1994 and `2.25 + (year % 7) * 0.5` thereafter. The revision date and values are invented for offline tests.
