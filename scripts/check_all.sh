#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
ruff check .
ruff format --check .
mypy --strict src scripts/validate_semantic_layer.py scripts/update_golden.py scripts/benchmark.py scripts/build_site.py scripts/run_pipeline.py tests/test_pipeline.py tests/test_orchestration.py
sqlfluff lint --dialect duckdb .
dbt --version
pytest
echo "all checks passed"
