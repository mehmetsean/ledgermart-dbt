# 0019 Two versions of the customer dimension

Status: accepted

## Problem
`dim_customer` has an enforced contract, so a column rename is a breaking change for anyone who reads the table by column name. The column `terms_days` is renamed to `payment_terms_days` to say what the days count. Readers of the old name need time to move, and the project had no example of how a dbt model changes its contract without breaking them on the same day.

## Options
1. Rename the column in place. One model, but every reader of `terms_days` breaks on the next build.
2. Add `payment_terms_days` next to `terms_days` and drop the old one later. No break, but both names sit in one contract and nothing in the project says when the old one goes.
3. Copy the model to a new name such as `dim_customer_new`. Readers move by hand, and the link between the two models is only in the names.
4. Use dbt model versions: v1 keeps `terms_days`, v2 has `payment_terms_days`, v2 is the latest, and v1 gets a deprecation date. Both versions are built, each with its own enforced contract.

## Decision
Use option 4.

- `models/marts/_marts.yml` declares `latest_version: 2` and the versions 2 and 1 under `dim_customer`. The top level columns are the v2 columns. v1 takes them all except `payment_terms_days` and adds `terms_days`, so the two contracts differ by that one column.
- The SQL is in `dim_customer_v1.sql` and `dim_customer_v2.sql`, the file names dbt looks for by default (https://docs.getdbt.com/reference/resource-properties/versions). Both select from `stg_customers`.
- v1 builds the relation `dim_customer_v1`, the default name for a version. v2 sets `alias: dim_customer`, so the latest version keeps the table name that readers already query, and the row count in the golden file did not change.
- v1 has `deprecation_date: 2027-06-30`.
- A `ref('dim_customer')` with no version resolves to the latest version. The relationships test from `fct_ar_open_item` uses that form and depends on v2. No model in the project reads `terms_days`, so no ref is pinned with `v=`. A reader who needs the old shape writes `ref('dim_customer', v=1)`.
- Generic tests are named per version, for example `unique_dim_customer_v1_customer_id` and `unique_dim_customer_v2_customer_id`, so each version keeps its key tests. The full list of mart test names is pinned in `MART_TESTS` in tests/test_marts.py.

Checks: in tests/test_marts.py, `test_customer_versions_differ_only_by_the_renamed_terms_column`, `test_each_customer_version_builds_its_own_relation` and `test_a_ref_without_a_version_resolves_to_the_latest`. They compare the declared and the built columns of both versions, check that each version builds its own relation with the expected name, latest version and deprecation date, and compile `ref('dim_customer')`, `v=2` and `v=1` to the relation each one names.

## Complexity
Each version is one select over the C customer rows, so a build reads the customers twice, O(C) each. Not measured.

## Consequences
- Both versions are tables, so the customer rows are stored twice until v1 is removed.
- The deprecation date is only a date in the YAML. Nothing in the project removes v1 on that date. After that date dbt only warns at parse time that v1 has passed its deprecation date, and it would also warn on any model that refs v1 (none does). The project does not run dbt with warn-error, so the build does not break. Check: `test_a_past_deprecation_date_only_warns` in tests/test_marts.py moves the date into the past on a copy of the project and runs both versions. Removing v1 means deleting `dim_customer_v1.sql` and its version entry, and the v1 lines in tests/test_marts.py.
- The table name `dim_customer` now has the v2 columns. A reader who queries the table directly, without dbt, sees the rename at once and has to switch to `dim_customer_v1` until the move is done.
- Only `dim_customer` is versioned. The other dimensions and facts keep one version.
