# ledgermart-dbt

ledgermart-dbt is planned to be a small, runnable dbt project that models a ledger as a finance star schema on DuckDB. The planned input is synthetic bookkeeping data. The planned output is a trial balance, an income statement, a balance sheet and AR and AP aging, with tests that encode accounting rules (every journal entry balances, assets equal liabilities plus equity, control accounts tie to open items). One command is planned to build the models, run every test and write a static docs site. No cloud account is planned to be needed.

Not affiliated with dbt Labs. dbt and DuckDB are named only to say what the project runs on.

Status: scaffold and raw loader only. There are no dbt models yet. The repo holds the project config, the license, the checks, the design documents and a raw loader (scripts/load_raw.py) that checks synthbiz files against their manifest before loading them to DuckDB. The plan is in [docs/spec.md](docs/spec.md), the short design is in [docs/design.md](docs/design.md) and the decisions are in [docs/adr](docs/adr).

## Planned layout

```mermaid
flowchart LR
    raw[raw tables] --> stg[staging views]
    stg --> int[intermediate models]
    int --> dims[dimensions]
    int --> facts[facts]
    dims --> rpt[reports]
    facts --> rpt
```

This diagram shows the planned layers. Only the raw layer exists, built by scripts/load_raw.py.

## Check it

1. `uv venv .venv`
2. `uv pip install --python .venv/bin/python -e ".[dev,dbt]"`
3. `. .venv/bin/activate && scripts/check_all.sh`

Optional: set `LEDGERMART_LICENSE_TEMPLATE` to the path of the license template file to run the template comparison test. CI does not set it, so that test runs only locally and is skipped otherwise.

The script runs ruff, the ruff format check, mypy in strict mode on `src`, sqlfluff, `dbt --version` and pytest. The same commands are in `.github/workflows/ci.yml`.

Checks run locally before the first pull request: all of the above, in a fresh virtual environment, on one machine with one Python version. The CI workflow runs the same commands as the local check. Only one Python version is run, so no multi-version claim is made.

## Honest limits

- The project is mostly a stub. The raw loader is built; the rest is planned.
- Only DuckDB is planned to be tested. Cloud warehouse profiles are planned as documentation only.
- Data is planned to be synthetic and from one fictional company. The models are planned to be a teaching and reference design. They are planned not to be a certified chart of accounts, GAAP or IFRS guidance, or a close or compliance tool.

## Disclaimer

Decision support only. Not legal, tax, accounting or assurance advice. No guarantee of compliance.

## Contributions

Outside code contributions are not accepted. Bug reports by issue are fine.

## License

All rights reserved. You may view the code and run it to evaluate it. Commercial use needs a paid license from Mehmet Tuzunkan: https://www.linkedin.com/in/mstuzunkan
