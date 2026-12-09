# Duet notes

Short notes on choices made during a review pass, one line each.

- 2026-12-09: Added SECURITY.md in the short form that ledgerfabric and ledgerlake use, since this repo had none.
- 2026-12-09: No CONTRIBUTING.md added. The README says outside code contributions are not accepted, and none of the related ledger repos has one.
- 2026-12-09: docs/SUMMARY.md repeats only what the README and the tests already state. It gives no timing or size numbers.
- 2026-12-09: In the review sandbox `dbt deps` could not reach hub.getdbt.com, so dbt_utils 1.4.1 was cloned by its tag into `dbt_packages` for the local test run. This is a sandbox network limit, not a repo problem.
- 2026-12-09: README commands run in a Linux sandbox (Python 3.13): `make setup` (apart from `dbt deps`, see above), `make all` with `WORK` set to a temporary folder (six steps ok, site written) and the lint, type and sqlfluff steps of `scripts/check_all.sh`. All worked as the README says. The full test suite was left to CI.
