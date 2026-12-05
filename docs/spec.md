# ledgermart-dbt spec (v0.1)

Status: the raw loader, the staging views, the intermediate models, the four dimensions, the general ledger line fact, the monthly trial balance, the income statement, the balance sheet, the open item facts, the aging reports, the cash bridge fact, the semantic layer file, the vendor snapshot with an invented second load, the dq_failures schema with the test summary, the mutation tests, the property-based and golden tests, the benchmark, the static docs site, the local pipeline runner, the slim CI script, the dbt exposure, the doc blocks, one dbt_utils test and the Snowflake and Databricks profile files (never run on a real service) are built (see README). Parts of the first plan that are not built are listed under Honest limits in the README.

## Problem

A reader who wants to see how a ledger is modeled in dbt (chart of accounts, journal lines, AR and AP, bank reconciliation, trial balance, statements) with tests that encode accounting rules needs a small, runnable, documented reference. ledgermart-dbt turns synthetic bookkeeping tables into a finance star schema on DuckDB (see the status line for what is built). After `dbt deps` has installed the dbt package, one command (`python scripts/build_site.py`) builds it, runs every dbt test and writes a static docs site. No cloud account is needed.

## Users

- Analytics engineers and BI developers who want to read a small reference that runs end to end.
- Trainers who need a runnable example with known data.

## Scope

Stack: dbt-core, dbt-duckdb, the dbt_utils package (one test), sqlfluff, pre-commit, pytest and a pinned commit of synthbiz (see DATA.md). Python 3.11 or newer is required (pyproject.toml), and the checks run on one Python version.

Input. Synthetic CSV tables for a chart of accounts, journal lines, vendors, customers, AP invoices and payments, AR invoices and receipts, bank transactions and reconciling items, plus a labels file of planted anomalies. A loader script (scripts/load_raw.py) writes them to a raw schema with load time and source hash columns. stg_labels (see models/staging) reads the labels file, and no mart reads it. No test uses the labels to show that the data quality checks find planted anomalies.

Layers.

1. Staging views, one per source table, no joins. Money stays in integer cents. Built, see models/staging.
2. Intermediate models, built, see models/intermediate: journal lines with account attributes and signed amounts, entry totals, a month end list, open AR and AP items, and a cash to bank bridge per month end.
3. Marts in a finance star schema.
   - Dimensions, built, see models/marts: `dim_date`, `dim_account`, `dim_customer` and `dim_vendor`, each a table with an enforced contract. `dim_customer` has two versions, each its own table with its own contract (ADR 0019). `dim_vendor` reads staging and shows the current load. The vendor history is in a separate snapshot, `snap_vendor` (see below).
   - Facts, built, see models/marts: `fct_gl_line`, one row per journal line, incremental by period with a lookback of one period and an enforced contract (ADR 0006).
   - Facts, built: `fct_trial_balance_monthly`, one row per account and month with opening, debits, credits and closing in integer cents and an enforced contract (ADR 0007).
   - Facts, built: `fct_ar_open_item` and `fct_ap_open_item`, grain open invoice at month end, with an aging bucket (see models/marts and ADR 0009). Built: `fct_cash_bridge_monthly`, grain month end, from the cash bridge intermediate model, with a boolean `ties_to_bank` (see models/marts and ADR 0010).
   - Reports: monthly income statement and monthly balance sheet, AR aging and AP aging are built.
4. Semantic layer, built, see models/marts: `semantic_models.yml` and `metrics.yml` with five semantic models (trial balance, income statement, AR open items, AP open items, cash bridge) and eight metrics (revenue, operating expense, net income, open AR, open AP, ending cash, total debits, total credits). The entities are account, period, customer and vendor. It is pinned to dbt-core 1.12.7 with dbt-metricflow 0.16.0 and validated with `dbt parse` and `mf validate-configs` (scripts/validate_semantic_layer.py, ADR 0011).

Tests.

- Generic tests on keys: unique, not null, relationships, accepted values. Built for the staging models (see models/staging/_staging.yml), for the dimensions, for `fct_gl_line` and for `fct_trial_balance_monthly` (models/marts/_marts.yml). The dimensions also have relationships tests from the intermediate models to `dim_date` and `dim_account`.
- Singular tests for accounting rules (tests/singular). Built: every journal entry balances; trial balance debits equal credits per period; trial balance totals per period equal those of `fct_gl_line`; no journal line points to an unknown account; assets equal liabilities plus equity at each month end, where equity includes the NET_INCOME_TO_DATE row; cumulative net income on the income statement equals the balance sheet row. Built: the AR and AP open items equal their control accounts at each month end, and each aging report equals its fact. Built: GL cash equals the bank balance plus the reconciling items at each month end and equals the trial balance closing of the CASH accounts.
- Unit tests with fixed inputs: sign handling for credit-normal accounts, period assignment in a close window and zero-amount lines, open items to date, overpayments and the cash bridge are built for the intermediate models (models/intermediate/_unit_tests.yml). A leap February, a close-window line, the year end and a quarter boundary are built for `dim_date`, and the full refresh, the lookback, the year end lookback and the empty table are built for `fct_gl_line`, and a two account roll forward, a quiet month and a year end close-window line are built for `fct_trial_balance_monthly`, and the signs of the income statement and the equity row of the balance sheet over two months are built for the two statements (models/marts/_unit_tests.yml). Bucket edges at 0, 30, 31, 60, 61 and 90 days, an overpayment, a null due date, report sums, an empty fact, an early receipt and an early payment are built for the open item facts, the aging reports and the intermediate models. A tie and a one-cent break in both directions are built for the cash bridge fact.
- Contracts are built on the five dimension models (the four dimensions, with `dim_customer` in two versions), `fct_gl_line`, `fct_trial_balance_monthly`, `rpt_income_statement_monthly`, `rpt_balance_sheet_monthly`, the two open item facts, the two aging reports and the cash bridge fact. A model version demonstration is built on `dim_customer`: v1 keeps `terms_days`, v2 renames it to `payment_terms_days` and is the latest (ADR 0019).
- Python tests that plant a break in a copy of the data and assert the matching test fails. Built for staging: duplicate key, orphan key, bad value, null, duplicate composite key (tests/test_staging.py). Built for the intermediate models (tests/test_intermediate.py): dropped receipt, shifted bank amount, unbalanced entry, each checked in the matching model. Built for the dimensions (tests/test_marts.py): a duplicate account, a duplicate customer, a null vendor name, a bad account type and an orphan account on a journal line, each checked against the matching test, plus a broken contract and a broken month end flag. Built for `fct_gl_line` (tests/test_fct_gl_line.py): the incremental result equals a full refresh after a new period and after a late line, and a model without the lookback misses the late line. Built for the singular tests (tests/test_trial_balance.py): an unbalanced entry and an unknown account, each checked against the matching test, and four broken copies of the trial balance model (a dropped credit, an off closing balance, an off opening balance and a dropped period). Built for the statements (tests/test_statements.py): a broken copy of each statement model, an unbalanced entry, a dropped earnings row, and a wrong sign in liabilities or revenue, each checked against the matching singular test. Built for the AR and AP ties (tests/test_aging.py): a deleted receipt or payment and a changed invoice amount in the data, a fact off by one cent, a report with zero amounts and a changed bucket edge. Built for the cash tie (tests/test_cash_bridge.py): a shifted bank amount, a deleted reconciling item, a fact shifted on both sides and a fact with a wrong flag. The cash breaks also fail the cash test in tests/test_trial_balance.py where a trial balance copy changes a cash account.
- Semantic layer, built: tests/test_semantic_layer.py queries every metric with `mf query` and compares it with plain SQL on the matching report (revenue, operating expense and net income on the income statement, open AR and open AP on the aging reports, ending cash on the cash bridge fact), checks revenue, expense, debits and credits against the journal, ending cash against the closing balance of the CASH accounts, net income against the balance sheet row, and the year grain. It queries open AR by aging bucket and by customer and revenue and expense by report section, and compares each with plain SQL. It plants a wrong measure, a data break, a bad column, an unknown measure and a dropped metric.
- Snapshot, built: `snapshots/snap_vendor.yml` records vendor history with the check strategy on vendor name, category and terms (ADR 0012). `scripts/make_second_load.py` makes the invented second load on a copy of the data: one rename, one change of terms and one new vendor, all marked as invented in DATA.md. Tests: one current row per vendor, windows that neither overlap nor leave a gap, two rows for a changed vendor and one for the rest (tests/test_snapshots.py, tests/test_second_load.py). `dim_vendor` is unchanged.
- Property-based tests, built (ADR 0014): tests/test_properties.py draws a seed and a month count, builds every model on the generated data and checks that every dbt test passes, trial balance debits equal credits, the balance sheet balances, `fct_gl_line` equals the raw journal lines, and open AR and open AP equal the control accounts. One fixed 14 month case runs the same checks across a year end. A golden file for seed 1 (tests/golden, synthetic data) holds key totals per period and mart row counts, with `scripts/update_golden.py` to regenerate it and a test that fails when it is stale.

Exposure and doc blocks, built: models/marts/exposures.yml names `finance_dashboard`, a dashboard that is not built, and models/docs.md holds doc blocks for finance terms (tests/test_project_parts.py).

Docs site, built (ADR 0016): `python scripts/build_site.py` generates synthetic data, loads it, runs `dbt build` and `dbt docs generate --static`, and writes a folder `site/` (ignored by git) with a landing page, a walkthrough, a limits page, one style file and the dbt docs as one file. The numbers on the pages are read from the built DuckDB file. The pages are plain HTML and CSS, with no script and no outside request. tests/test_site.py checks the pages against hand-derived numbers and the golden file, checks links and the absence of outside URLs, and runs a browser check at desktop width and 375 px when `BROWSER_CHECK_DIR` is set. The Mermaid layout diagram in the README is built. The model descriptions are in [models.md](models.md).

Orchestration, built (ADR 0017): `scripts/run_pipeline.py` runs generate, load raw, snapshot, source freshness, build and docs generate in that order, stops at the first failure with its exit code and prints one timing line per step. The Make targets `data`, `build`, `test`, `docs`, `bench` and `all` sit next to `setup` and `check`. [orchestration.md](orchestration.md) maps the steps to Airflow and Dagster tasks in text. No scheduler was run.

Slim CI, built (ADR 0018): `scripts/slim_ci.py` runs `dbt build --select state:modified+ --defer --state <folder> --full-refresh`, which builds the selected models and runs their tests. Its inputs are one local state folder with the production manifest and the production database file, which it only reads. It copies the database into a new or empty output folder, and dbt writes only to that copy. `--defer` gives no benefit in this setup: every parent that is not selected must already be in the production database file, and no tested run succeeds because of it. In the tested cases, a change to the schema name macro, a change to the hook macros and a new hook entry select nothing. tests/test_slim_ci.py checks the selection and the refused inputs. See [ci.md](ci.md). No remote artifact store was used.

Profiles. DuckDB is the only tested profile. Snowflake and Databricks profile files are built as documentation only, with environment variables and no credentials in the repo (see [profiles.md](profiles.md)). They were never run on a real service.

## Non-goals

- No cloud warehouse run, no hosted docs, no scheduler service.
- No budget, forecasting, consolidation, FX, intercompany, payroll or tax.
- No anomaly detection product.
- No real or employer data and no real ERP schema.
- No claim that the models fit any real ledger. They are built and tested on the synthetic tables only.
- No outside code contributions.

## Design choices

See [docs/design.md](design.md) and [docs/adr](adr). In short: DuckDB is used for a no-account build, a Python loader fills the raw layer, money is kept in integer cents, and models are layered so shared logic is written and tested once.

## Complexity

With N journal lines, A accounts, P periods and I open invoices, the expected costs are: staging is a scan, O(N). The entry totals are one hash aggregate, O(N). The trial balance is built as one aggregate plus a window sum over a grid of accounts and months, O(A P log P) per the sort, and the open item facts and aging reports are built as projections and one hash aggregate over I open item rows, O(I + 6 P) (ADR 0009). None of these costs is measured. The benchmark (below) covers 78 to 30814 journal lines, and the times show no clear growth with size at that range, so it shows no growth rate. The naive report queries are O(N + A P log P) by the same reading, not measured either (ADR 0015).

## Benchmark

Built: `python scripts/benchmark.py`. For the trial balance, the income statement and the balance sheet it compares the layered build with one self-contained naive query per report on the raw tables (DuckDB), checks that the results are equal row for row (a difference stops the run), and writes the median of three runs at four sizes to [docs/benchmark.md](benchmark.md), with the machine and the commands. In the recorded run the layered build is slower than the naive query at every size, so no speed claim is made for the layers (ADR 0015). The recorded timings were measured before the dbt_utils package was added to the project.

## Liability

Decision support only. Not legal, tax, accounting or assurance advice. No guarantee of compliance. The models are a teaching and reference design on synthetic data. They are not a certified chart of accounts, GAAP or IFRS guidance, or a close or compliance tool. Output is called an analysis.

## License

All rights reserved by Mehmet Tuzunkan. See the README. Third-party parts keep their own licenses, listed in THIRD_PARTY_NOTICES.md.

## Honest limits

- Only DuckDB is tested, on one fictional company.
- The snapshot history comes from an invented change set of three vendor changes, not from real vendor changes. Only vendors are snapshotted.
- Benchmark numbers come from generated data on one machine, at most about thirty thousand journal lines.
- The semantic layer file is validated only with the pinned version, and only on DuckDB.
