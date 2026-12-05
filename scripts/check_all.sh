#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
ruff check .
ruff format --check .
mypy --strict src scripts/validate_semantic_layer.py scripts/update_golden.py scripts/benchmark.py scripts/build_site.py scripts/run_pipeline.py scripts/slim_ci.py tests/test_pipeline.py tests/test_orchestration.py tests/test_slim_ci.py tests/test_profiles.py tests/test_project_parts.py tests/test_readme_commands.py tests/dbt_helpers.py tests/test_dbt_helpers.py
sqlfluff lint --dialect duckdb .
dbt --version
dbt deps
git diff --exit-code package-lock.yml
pytest
echo "all checks passed"
