# Design

Status: the code is a stub. This page describes the planned design.

## Problem
A reader who wants to see how a ledger is modeled in dbt has to find a small project that runs without a cloud account and checks accounting rules. This project is planned to be that reference, built on synthetic data.

## Constraints
- It runs on a laptop with no account, and CI uses the same code path.
- Every claim in the docs has a command that checks it.
- It is small enough to read in about an hour.

## Planned layers
1. Raw tables loaded by a small Python script, with a load time and a source hash on every row.
2. Staging views, one per source table, no joins.
3. Intermediate models for shared logic: signed amounts, entry totals, open items, cash bridge.
4. Marts: dimensions, facts at journal line grain and account by period grain, and report models.

## Checks
- Generic dbt tests on keys.
- Singular SQL tests for accounting rules.
- Unit tests with fixed inputs for edge cases such as aging bucket edges.
- Python tests that plant a break in the data and assert the matching test fails.

## Decisions
See the records in [docs/adr](adr).
