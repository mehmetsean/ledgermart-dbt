#!/usr/bin/env bash
set -euo pipefail
# set LEDGERMART_LICENSE_TEMPLATE to the license template path to run the template test
cd "$(dirname "$0")/.."
ruff check .
ruff format --check .
mypy --strict src
sqlfluff lint --dialect duckdb .
dbt --version
pytest
echo "all checks passed"
