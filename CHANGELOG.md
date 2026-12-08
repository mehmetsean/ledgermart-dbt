# Changelog

## Unreleased

- The benchmark was rerun with the dbt_utils package in place. A fresh dbt run of a report chain now takes 4.2 to 5.4 seconds and the naive query 13.5 to 21.1 milliseconds (synthetic data, one machine, Apple M4), and the note about the old timings is gone.
- `dim_customer` has two dbt model versions: v2 renames `terms_days` to `payment_terms_days` and is the latest, v1 keeps the old column and is planned to be deprecated on 2027-06-30.
