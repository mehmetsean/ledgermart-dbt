# Third-party notices

ledgermart-dbt has no third-party runtime dependencies in its own package.

The optional dbt extra installs dbt-core and dbt-duckdb, and with them DuckDB. Dev tools (pytest, pytest-cov, hypothesis, ruff, mypy, sqlfluff, pre-commit) are installed for checks. The build tool hatchling is used to build the package. Each of these keeps its own license. Licenses as listed in the installed package metadata:

- dbt-core: Apache-2.0
- dbt-duckdb: Apache-2.0 (the package metadata says Apache-2)
- duckdb: MIT
- pytest: MIT
- pytest-cov: MIT
- hypothesis: MPL-2.0
- ruff: MIT
- mypy: MIT
- sqlfluff: MIT
- pre-commit: MIT
- hatchling 1.33.0: MIT

Planned: dbt package dependencies and synthbiz are listed here with their licenses when they are added.
