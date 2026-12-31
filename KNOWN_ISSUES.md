# Known issues

Machine-readable registry: `src/qazdatakit/known_issues.json`.

## KI-001…KI-005 — BNS `labor.regional_unemployment` (5 publisher rows)

The BNS workbook contains five unemployment-rate rows whose published value
contradicts the publisher's own unemployed/labour-force counts on the same
file, and (for KI-001) the officially communicated rate.

| KI | Date | Region | Published | Derived (u/f·100) | Δ pp |
|---|---|---|---|---|---|
| KI-001 | 2019 | Kazakhstan | 3.6 | 4.7785 | 1.18 |
| KI-002 | 2023 | East Kazakhstan | 3.4 | 4.65 | 1.25 |
| KI-003 | 2018 | Pavlodar | 4.4 | 4.7504 | 0.35 |
| KI-004 | 2022 | Zhambyl | 4.8 | 4.9622 | 0.16 |
| KI-005 | 2016 | North Kazakhstan | 5.1 | 4.9662 | 0.13 |

KI-001 verified to cell BD6 of the publisher workbook; official 2019 figure
reported elsewhere is ~4.8%. Publisher values are **never overwritten** —
they are flagged, not edited.

### What you see per quality mode

- `warn` (default): the frame is returned with `df.attrs['quality_flags']`
  listing each affected row (id, published/derived values, source, severity).
- `strict`: `DataError` is raised listing the defects in the selection.
- `raw`: publisher data returned untouched, no flags.

Set the mode on the client: `Kazakhstan(quality="strict"|"warn"|"raw")`,
CLI example: `qazdata fetch labor.regional_unemployment --quality strict`.

### Status

An inquiry to BNS describing the five discrepancies is drafted in
`docs/bns-inquiry.md` and has **not** been sent yet.

## Operational note — stat.gov.kz reachability

An earlier review encountered DNS failures. BNS responded during the
2026-12-29 review. BNS-facing tests are gated separately from the offline suite
so an outage never passes silently as a green run.
