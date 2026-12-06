# Changelog

## Unreleased

- The benchmark was rerun with the dbt_utils package in place. A fresh dbt run of a report chain now takes 4 to 6 seconds and the naive query 10 to 30 milliseconds (synthetic data, one busy machine), and the note about the old timings is gone.
- `dim_customer` has two dbt model versions: v2 renames `terms_days` to `payment_terms_days` and is the latest, v1 keeps the old column and is planned to be deprecated on 2027-06-30.
