#!/bin/sh
# Run from a checkout with uv, a synced .venv and cached build tools.
set -eu
cd "$(dirname "$0")/.."
export UV_CACHE_DIR="$PWD/.uv-cache" UV_TOOL_DIR="$PWD/.uv-cache/tools" UV_OFFLINE=1
export PATH="$PWD/.venv/bin:$PATH"
uv lock --check
uv sync --locked --all-extras --inexact
ruff format --check src tests scripts examples
ruff check src tests scripts examples
mypy src
python -m pytest -m 'not live' -q --cov=qazdatakit
uv build
python scripts/check_dist.py
uvx twine check --strict dist/qazdatakit-*.whl dist/qazdatakit-*.tar.gz
