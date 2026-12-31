# Contributing

Read [architecture](https://github.com/abdrsan/qazdatakit/blob/master/ARCHITECTURE.md), [source terms](SOURCES.md) and the [code of conduct](CODE_OF_CONDUCT.md). Start with a short description of the user problem and publisher reference. Prefer one connector or regression per change.

```sh
uv sync --locked --all-extras
source .venv/bin/activate
ruff check src tests scripts examples
ruff format --check src tests scripts examples
mypy src
pytest
pytest --live -m live
uv build
python scripts/check_dist.py
```

The live command makes public network calls. Default tests use recorded fixtures and local stdio only. For new contracts record origin, date, license and exact extraction steps. Include a failure case, missing observations and unit tests. Avoid committing personal records or keys. Document filters, units, localization, API changes and limitations in the PR.

## Local release checks

Run `sh scripts/check_local.sh` from a prepared macOS or Linux checkout.
The script uses the existing uv cache, checks the lock, runs lint, typing,
offline tests and coverage, rebuilds dist and verifies the archives with
Twine and a local Markdown link check. First-time setup needs the sync
and build above plus `uvx twine --version` with `UV_CACHE_DIR=.uv-cache`.
Use `uv audit --locked` separately for a current advisory check.
Local success covers only the current operating system and interpreter.

Public upstream pushes and pull requests run offline CI. The suite includes CLI and MCP stdio checks. Live Data Health runs weekly and on demand. Data Refresh checks metadata by cohort. Both network workflows require QDK_CHECKS=enabled on the public upstream. Keep downloads private. See [refresh policy](docs/living.md).

During an outage at stat.gov.kz, use `pytest --live -m "live and not bns"` to check the other publishers. Retry `pytest --live -m "live and bns" -x` separately. The latter includes mixed panels and stdio calls that depend on BNS. Record the outcome and exclusions for each run.
