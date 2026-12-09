# Summary

A two minute read on what this repo is and how to check it.

## What it solves

Ledger reports can be wrong in ways that only show up across whole tables: a journal entry that does not balance, a balance sheet that does not tie, or AR and AP that drift from their control accounts. This repo is a small dbt project on DuckDB that models a ledger as a finance star schema and turns those accounting rules into tests. It runs on a laptop with no cloud account.

## How it works

1. A Python loader (`scripts/load_raw.py`) checks synthetic bookkeeping files against their manifest hashes and loads them into DuckDB.
2. dbt builds staging views, intermediate tables, four dimensions, an incremental general ledger line fact, a monthly trial balance, an income statement, a balance sheet, AR and AP aging, a monthly cash bridge and a semantic layer with eight metrics.
3. Twelve singular tests check the accounting rules. Python tests plant a break for each one and check that the test fails, and property tests run the build over random seeds.
4. `scripts/build_site.py` writes a static docs site with numbers read from the built database.

## How to run it

You need Python, [uv](https://docs.astral.sh/uv/) and a network connection for `dbt deps`.

```
make setup
make all
```

`make all` generates the data, loads it, runs the snapshot and `dbt build`, and writes the site to `build/pipeline/site`. The full check (lint, types, sqlfluff, tests) is `. .venv/bin/activate && scripts/check_all.sh`. CI on GitHub Actions runs the same commands.

## What it shows

- dbt models in layers, with enforced contracts, an incremental fact, model versions, a vendor snapshot and a semantic layer.
- Tests that encode accounting rules, checked by planted breaks, property tests and a golden file of key numbers.
- A local pipeline runner, a slim CI script and a CI workflow.

## Limits

The data is synthetic and comes from one fictional company. Only DuckDB is tested. The Snowflake and Databricks profiles were never run on a real service. In the recorded benchmark the layered build is slower than one naive query per report, so the layers are there for shared logic and tests, not speed. The full list is under Honest limits in the [README](../README.md).
