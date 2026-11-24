# Third-party notices

ledgermart-dbt has no third-party runtime dependencies in its own package.

The optional dbt extra installs dbt-core and dbt-duckdb, and with them DuckDB. Dev tools (pytest, pytest-cov, hypothesis, ruff, mypy, sqlfluff, pre-commit) are installed for checks. The build tool hatchling is used to build the package. Each of these keeps its own license.

Planned: dbt package dependencies and synthbiz are listed here with their licenses when they are added.
