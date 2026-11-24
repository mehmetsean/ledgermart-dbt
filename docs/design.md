# Design

Status: the raw loader and the staging views are built (see README). The other layers are planned. This page describes the planned design.

## Problem
A reader who wants to see how a ledger is modeled in dbt has to find a small project that runs without a cloud account and checks accounting rules (planned). This project is planned to be that reference, built on synthetic data.

## Constraints
- It is planned to run on a laptop with no account, with CI on the same code path.
- Every claim in the docs is planned to have a command that checks it.
- It is planned to be small enough to read in a short session.

## Planned layers
1. Raw tables loaded by a small Python script (scripts/load_raw.py), which adds a load time and a source hash to every row.
2. Staging views, one per source table, no joins. Built: rename, cast and trim, money stays in integer cents, descriptions and generic tests on every model.
3. Intermediate models for shared logic: signed amounts, entry totals, open items, cash bridge.
4. Marts: dimensions, facts at journal line grain and account by period grain, and report models.

## Checks
- Generic dbt tests on keys (built for staging).
- Singular SQL tests for accounting rules.
- Unit tests with fixed inputs for edge cases such as aging bucket edges (planned).
- Python tests that plant a break in the data and assert the matching test fails (built for staging, tests/test_staging.py).

## Decisions
See the records in [docs/adr](adr).
