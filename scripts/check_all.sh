#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
ruff check .
ruff format --check .
mypy --strict src scripts tests
sqlfluff lint --dialect duckdb .
dbt --version
dbt deps
git diff --exit-code package-lock.yml
pytest
echo "all checks passed"
