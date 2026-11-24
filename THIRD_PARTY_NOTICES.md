# Third-party notices

The ledgermart-dbt package has one third-party runtime dependency, DuckDB (pinned 2.0.1), used by the raw loader.

The optional dbt extra installs dbt-core and dbt-duckdb. Dev tools (pyyaml, pytest, pytest-cov, hypothesis, ruff, mypy, sqlfluff, pre-commit) are installed for checks. The build tool hatchling is used to build the package. Each of these keeps its own license. Licenses as listed in the installed package metadata:

- dbt-core: Apache-2.0
- dbt-duckdb: Apache-2.0 (the package metadata says Apache-2)
- duckdb: MIT
- pyyaml 6.0.4: MIT
- pytest: MIT
- pytest-cov: MIT
- hypothesis: MPL-2.0
- ruff: MIT
- mypy: MIT
- sqlfluff: MIT
- pre-commit: MIT
- hatchling 1.33.0: MIT

synthbiz, pinned to commit e60de62 (own repo, all rights reserved), is a dev dependency that generates the input data.

Planned: dbt package dependencies are listed here with their licenses when they are added.
