# Profiles

Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan.

Only DuckDB is tested (`profiles/duckdb/profiles.yml`). The two files below were never run on a real service. Their adapters are not dependencies of this repo and were not installed for any check. The raw loader writes only to DuckDB, and the models and macros are written and tested only on DuckDB, so expect work before a build passes on another warehouse.

The files hold no credentials. Every connection value is read from an environment variable with no default. Do not write a value into the file.

dbt replaces the value of a variable whose name starts with `DBT_ENV_SECRET` with `*****` in its logs ([dbt env_var](https://docs.getdbt.com/reference/dbt-jinja-functions/env_var), read on 2026-11-25). The names below do not use that prefix, so do not expect that masking for them.

The key names follow the dbt setup pages for [Snowflake](https://docs.getdbt.com/docs/local/connect-data-platform/snowflake-setup) and [Databricks](https://docs.getdbt.com/docs/local/connect-data-platform/databricks-setup), read on 2026-11-25.

## How to try one (not run)

1. Make a folder outside the repo.
2. Copy one profile file into it and name the copy `profiles.yml`.
3. From the repo folder, run `make setup`, then `. .venv/bin/activate`.
4. Install the matching adapter into that environment: `uv pip install --python .venv/bin/python dbt-snowflake` or `uv pip install --python .venv/bin/python dbt-databricks`. No version was tested.
5. Set every variable in the table of that service.
6. Run `dbt debug --profiles-dir <your folder>` from the repo folder.

## Snowflake (never run on a real service)

File: `profiles/snowflake.yml`. It uses user and password login. The dbt setup page also describes other login methods.

| Variable | Profile key |
| --- | --- |
| `SNOWFLAKE_ACCOUNT` | `account` |
| `SNOWFLAKE_USER` | `user` |
| `SNOWFLAKE_PASSWORD` | `password` |
| `SNOWFLAKE_ROLE` | `role` |
| `SNOWFLAKE_DATABASE` | `database` |
| `SNOWFLAKE_WAREHOUSE` | `warehouse` |
| `SNOWFLAKE_SCHEMA` | `schema` |

## Databricks (never run on a real service)

File: `profiles/databricks.yml`. It uses token login. The dbt setup page also describes OAuth login.

| Variable | Profile key |
| --- | --- |
| `DATABRICKS_HOST` | `host` |
| `DATABRICKS_HTTP_PATH` | `http_path` |
| `DATABRICKS_TOKEN` | `token` |
| `DATABRICKS_CATALOG` | `catalog` |
| `DATABRICKS_SCHEMA` | `schema` |

## Checks

`pytest tests/test_profiles.py --no-cov` parses both files, checks that every connection value is an environment variable and compares the tables above with the files. It does not connect to any service.
