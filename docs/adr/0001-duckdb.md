# 0001 DuckDB through dbt-duckdb

Status: accepted

## Problem
The project needs a warehouse that runs on a laptop and in CI with no account.

## Options
1. A cloud warehouse trial. It is expected to need an account and is not expected to run offline in CI.
2. Postgres in a container. It needs a container in CI and adds setup.
3. DuckDB through dbt-duckdb. One local file and no account.

## Decision
Use option 3. The trade-off is dialect and feature gaps against cloud warehouses. Cloud profiles are planned as documentation only and are planned to be marked untested.
