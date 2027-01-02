# Release notes

## 0.1.0a2 · In development

Available from [master](https://github.com/abdrsan/qazdatakit/tree/master). No release tag or published packages for this version. [Installation and examples](README.md#development-preview) · [Русский](README.ru.md#analytics) · [Changelog](CHANGELOG.md)

- Use `qazdata --version` to check the CLI build. Archive version numbers refer to local data captures.
- Calculate calendar changes, moving averages, indexes and compound growth with `analyze`.
- Rank comparable BNS indicators with `compare-regions`. The existing `compare` command still requires private Atlas inputs.
- Write a new local workbook and metadata file with `report economy`. Choose a different name for each run.
- MCP adds `analyze_series`, `rank_regions` and `economy_report`. The MCP report returns data without writing files.

## [v0.1.0a1 · Public Alpha · January 2, 2027](https://github.com/abdrsan/qazdatakit/releases/tag/v0.1.0a1)

**Public Alpha — experimental software, not yet recommended for production use.**

Explore 100 Kazakhstan series from six sources through Python, the CLI and MCP. Fetch observations on demand, compare local versions and cite the exact data used in an analysis.

## Try it

Use Git and Python 3.11–3.14 in a fresh virtual environment.

```sh
python -m pip install "qazdatakit[export,mcp] @ git+https://github.com/abdrsan/qazdatakit.git@v0.1.0a1"
qazdata refresh study.sqlite population
qazdata status population --warehouse study.sqlite
qazdata cite population --warehouse study.sqlite --format apa
```

## Verification and limits

Local macOS tests of the release code passed on Python 3.11–3.14 with 343 offline passes per interpreter. One private Atlas snapshot test was skipped. All 113 live checks passed on December 31, 2026. Hosted CI was blocked before execution. Windows and Linux remain unverified for this release. Scheduled refresh is unconfirmed. Run refresh locally.

Publisher outages, delays and revisions can affect results. OWID Energy is a frozen historical release. KI-001 flags a discrepancy in 2019 national unemployment figures from BNS. Keep archives private and check [data rights](https://github.com/abdrsan/qazdatakit/blob/v0.1.0a1/DATA_LICENSES.md) before sharing.

[English guide](https://github.com/abdrsan/qazdatakit/blob/v0.1.0a1/README.md) · [По-русски](https://github.com/abdrsan/qazdatakit/blob/v0.1.0a1/README.ru.md) · [Report an issue](https://github.com/abdrsan/qazdatakit/issues)
