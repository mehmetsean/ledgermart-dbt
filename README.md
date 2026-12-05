# ledgermart-dbt

**Problem.** Ledger reports can be wrong in ways that only show up across whole tables: an entry that does not balance, a balance sheet that does not tie, or AR and AP that drift from their control accounts.

**What was measured.** Each of twelve singular tests was run after a break was planted in the loaded data, the built tables or a model's SQL (tests/test_mutations.py). The eight metrics were compared with a plain SQL query in every month (tests/test_semantic_layer.py). The key numbers for seed 1 were compared with a golden file (tests/golden). A layered dbt build was timed against a naive query for each report ([docs/benchmark.md](docs/benchmark.md)).

**Result.** On synthetic data, every planted break fails its test and a clean build passes all twelve. The eight metrics match their SQL. For seed 1 and two months, debits equal credits in each month, and January 2025 totals 1,251,667.77 on each side. In the recorded run, a fresh dbt run of a report chain took 3 to 6 seconds and the naive query 10 to 30 milliseconds, at 78 to 30814 journal lines, so the layers are kept for shared logic, not speed. Those timings were recorded before the dbt_utils package was added and were not rerun.

A small dbt project that models a ledger as a finance star schema on DuckDB. It turns synthetic bookkeeping tables into a trial balance, an income statement, a balance sheet, AR and AP aging, a monthly cash bridge and a semantic layer with eight metrics. Tests encode accounting rules: every journal entry balances, assets equal liabilities plus equity, the control accounts tie to the open items, and GL cash ties to the bank plus reconciling items. It runs on a laptop with no cloud account.

Not affiliated with dbt Labs. dbt and DuckDB are named only to say what the project runs on.

## Check it

Build the site with the default settings (seed 1, 12 months, small size). The home page shows the journal line and entry counts, the number of dbt tests passed and the month ends where GL cash ties to the bank.

1. `uv venv .venv`
2. `uv pip install --python .venv/bin/python -e ".[dev,dbt]"`
3. `. .venv/bin/activate && dbt deps` downloads the one dbt package. It needs a network connection. Without the package dbt stops.
4. `python scripts/build_site.py`
5. Open `site/index.html` in a browser. The numbers on the home page come from the build output.

The home page of a build with the default settings (synthetic data):

![Home page of the built site with line, entry, test and cash tie counts from synthetic data](docs/screenshots/site-home.png)

After `dbt deps`, `python scripts/build_site.py` builds the site on your machine: it generates synthetic data, loads it, runs `dbt build` and `dbt docs generate`, and writes plain HTML and CSS. It has a walkthrough with numbers read from the built database, the dbt docs and a limits page. There is no hosted copy. Two screenshots are in [docs/screenshots](docs/screenshots).

To run the whole pipeline: `make setup` (it also runs `dbt deps`), then `make all`. It generates synthetic data, loads it, runs the snapshot, source freshness and `dbt build`, and writes the docs site to `build/pipeline/site`, with one timing line per step. It stops at the first failed step. See [docs/orchestration.md](docs/orchestration.md).

Checks:

- Full local check (lint, types, tests): `. .venv/bin/activate && scripts/check_all.sh`.
- No script measures how long the full check takes, so no time is given here.
- A subset of the tests: `pytest --no-cov tests/test_version.py tests/test_license.py tests/test_readme_numbers.py tests/test_loader_tiny.py`.
- Optional: set `LEDGERMART_LICENSE_TEMPLATE` to the path of the license template file to run the template comparison test.
- Optional: set `BROWSER_CHECK_DIR` to run the browser check of the site (desktop and 375 px, no overflow, no console errors, no outside requests, on the three pages written here). CI does not run it.
- A test whose variable is not set is skipped. `pytest -rs --no-cov` lists each skip with its reason.

Browser check setup. It needs node, npm and a network connection. With `.venv` activated, run these from the repo folder:

1. `npm install --prefix build/browser-check playwright@1.64.1`
2. `build/browser-check/node_modules/.bin/playwright install chromium` downloads the browser into the Playwright cache of your user.
3. `BROWSER_CHECK_DIR="$PWD/build/browser-check" pytest --no-cov tests/test_site.py`

The value must be an absolute path. The steps were run once by hand on macOS. No script in the repo repeats that run: `git grep -n "playwright install" -- scripts Makefile .github` prints nothing. Other systems are not tested.

To run the models by hand, first do steps 1 to 3 above, then activate the environment in your shell with `. .venv/bin/activate` and run these from the repo folder:

1. `python -P -m synthbiz generate --seed 1 --months 12 --size small --out build/data`
2. `python scripts/load_raw.py build/data ledgermart.duckdb`
3. `dbt build --profiles-dir profiles/duckdb`

If you load a different data set into the same database, run `dbt build --full-refresh --profiles-dir profiles/duckdb`. Without it the incremental table can keep rows of the old data. The vendor snapshot is not reset and keeps its history.

The database path comes from the environment variable `LEDGERMART_DB` and defaults to `ledgermart.duckdb`. The profile holds no credentials. The loader refuses a resolved path that holds `*`, `?`, `[`, `]`, `#` or a backslash. It also refuses a database whose `.wal`, `.tmp`, `.wal.checkpoint` or `.wal.recovery` side file is a symbolic link or holds one. Hard links are not detected.

## What is built

The list below is what is built. Parts of the first plan that are not built are listed under Honest limits.

- Raw loader (scripts/load_raw.py): checks synthbiz files against their manifest, then loads them to DuckDB.
- Staging views, intermediate tables and four dimensions (models/staging, models/intermediate, models/marts).
- Facts and reports: `fct_gl_line` (incremental), `fct_trial_balance_monthly`, `rpt_income_statement_monthly`, `rpt_balance_sheet_monthly`, the AR and AP open item facts and aging reports, and `fct_cash_bridge_monthly`.
- Semantic layer: five semantic models and eight metrics, checked against plain SQL.
- Vendor snapshot with a script for an invented second load.
- dbt model versions on `dim_customer`: v1 keeps `terms_days`, v2 renames it to `payment_terms_days` and is the latest, and v1 has a deprecation date ([ADR 0019](docs/adr/0019-customer-model-versions.md), tests/test_marts.py).
- Twelve singular tests (tests/singular), failed rows in the `dq_failures` schema and the view `dq_test_summary`. Two tests only warn on purpose: the null due date checks on AR and AP invoices, which land in the NO_DUE_DATE aging bucket ([ADR 0009](docs/adr/0009-open-items-and-aging.md)).
- A planted break for each singular test, property-based tests over random seeds, one 14 month case that crosses a year end, and a golden file of key numbers for seed 1 (tests/golden).
- A benchmark against naive report queries (docs/benchmark.md).
- A dbt exposure (`finance_dashboard`, for a dashboard that is not built here), doc blocks for finance terms (models/docs.md) and one test from the dbt_utils package: the staging journal lines have as many rows as the raw table (tests/test_project_parts.py).
- The static docs site (scripts/build_site.py) with a browser check.
- A local pipeline runner (scripts/run_pipeline.py) with Make targets.
- A slim CI script (scripts/slim_ci.py) that builds changed models and their children and runs their tests ([docs/ci.md](docs/ci.md)). Its inputs are one local state folder with the production manifest and the production database file, which it only reads. It copies the database into a new or empty output folder, and dbt writes only to that copy. It was never run against a remote artifact store.
- Snowflake and Databricks profile files that hold only environment variables. They were never run on a real service ([docs/profiles.md](docs/profiles.md)).

The per-model notes and the tests of each layer are in [docs/models.md](docs/models.md). The plan is in [docs/spec.md](docs/spec.md), the short design is in [docs/design.md](docs/design.md) and the decisions are in [docs/adr](docs/adr).

## Layout

```mermaid
flowchart LR
    raw[raw tables] --> stg[staging views]
    stg --> int[intermediate models]
    int --> dims[dimensions]
    int --> facts[facts]
    dims --> rpt[reports: statements and aging]
    facts --> rpt
```

## Benchmark

With `.venv` activated, `python scripts/benchmark.py` compares the layered build with one self-contained naive query per report (trial balance, income statement, balance sheet) on synthetic data. `--runs` takes 1 to 100. It stops if the two differ in any row, then writes [docs/benchmark.md](docs/benchmark.md). The recorded run on one machine (Apple M4) shows 3 to 6 seconds for a fresh `dbt run` of a report chain (dbt start up and a database copy included) against 10 to 30 milliseconds for the naive query, at 78 to 30814 journal lines. The layered build is slower at every size tried, so the layers are for shared logic and tests, not speed. The growth rate with size is not measured. The recorded timings were measured before the dbt_utils package was added to the project, and the benchmark was not rerun since. See [ADR 0015](docs/adr/0015-benchmark.md).

## Honest limits

- Only DuckDB is tested. The Snowflake and Databricks profiles were never run on a real service, and the models are written for DuckDB.
- Slim CI runs on local folders and a full copy of the DuckDB file. `--defer` gives no benefit in this setup: every parent that is not selected must already be in the production database file, and no tested run succeeds because of it. In the tested cases, a change to `macros/generate_schema_name.sql`, a change to the hook macros in `macros/dq_results.sql` and a new hook entry in `dbt_project.yml` select nothing ([docs/ci.md](docs/ci.md)). No remote artifact store was used.
- Data is synthetic, generated by synthbiz at the pinned commit (see DATA.md), and from one fictional company. The models are a teaching and reference design. They are not a certified chart of accounts, GAAP or IFRS guidance, or a close or compliance tool.
- There is no year end close. The balance sheet carries a net income to date row.
- Not built:
  - Tests that use the labels file of planted anomalies. Nothing here shows that the dbt tests find those anomalies. The tests encode accounting rules, and their planted breaks are the ones in tests/.
  - A cross-check of the dbt tests against the checks of synthbiz.
  - A customer snapshot. Only vendors have history.
  - A script that rebuilds every number in this file. tests/test_readme_numbers.py checks some of them against repo files.
  - A timing comparison of incremental and full refresh runs. The tests compare their rows only.
  - A docs/walkthrough.md that follows one entry with queries. The walkthrough page of the site shows totals and no queries.
  - The dashboard that the exposure names.
  - Report columns in currency units. The report models keep integer cents.
- The benchmark uses seed 1 and the median of three runs in the recorded file. It does not time the dbt tests or report the database size.
- The dbt package check is a single row count test. It passes when the staging view is empty. The dbt_expectations package and the dbt_utils recency and expression_is_true tests are not used.
- CI does not upload the dbt artifacts.
- No input data set is stored in the repo. The file tests/golden/seed1_months2_small.json is committed: it holds key numbers derived from synthetic data and carries the notice. The file docs/benchmark.md holds counts and timings measured on synthetic data and carries it too. The screenshots in docs/screenshots show numbers from a synthetic data build.
- No scheduler ran in this repo. The mapping to Airflow and Dagster tasks is text only.
- The checks run on one Python version. The CI workflow runs the same commands as the local check.
- The benchmark covers at most about thirty thousand journal lines on one machine.
- The numbers on the site come from one seed and one fictional company. They show that the checks run, not that the models fit a real ledger.

## Disclaimer

Decision support only. Not legal, tax, accounting or assurance advice. No guarantee of compliance.

## Contributions

Outside code contributions are not accepted. Bug reports by issue are fine.

## License

All rights reserved. You may view the code and run it to evaluate it. Commercial use needs a paid license from Mehmet Tuzunkan: https://www.linkedin.com/in/mstuzunkan
