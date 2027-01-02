# QazDataKit v0.1.0a1 · Public Alpha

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
