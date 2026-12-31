# Third-party notices

Runtime dependencies (all permissive licenses, verified via `uv audit` +
license review, 2026-12-27):

| Package | License | Use |
|---|---|---|
| pandas | BSD-3-Clause | DataFrame core |
| httpx | BSD-3-Clause | HTTP transport |
| pydantic | MIT | Response models |
| defusedxml | Python (PSF-style) | Safe XML parsing |
| openpyxl | MIT | XLSX workbook reads |
| mcp *(optional `mcp` extra)* | MIT | MCP server |
| pyarrow *(optional `export`/`polars` extras)* | Apache-2.0 | Parquet export |
| polars *(optional `polars` extra)* | MIT | Alt DataFrame |

Dev-only (not shipped in the wheel): pytest, pytest-cov, coverage, ruff,
mypy, pandas-stubs, ast-serialize.

## Test fixtures

Offline fixtures use synthetic observations and public schema identifiers
for WDI, NBK and BNS. See `tests/fixtures/README.md` in the checkout.
Fixtures are excluded from the wheel and source distribution.
