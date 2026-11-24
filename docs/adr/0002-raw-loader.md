# 0002 Raw layer loaded by a script

Status: accepted

## Problem
Source freshness and lineage need a load time and a source hash on each raw row.

## Options
1. dbt seeds, CSV files kept in the repo and loaded by `dbt seed`. No load time or source hash columns come with them.
2. External CSV files declared as dbt sources.
3. A small Python loader that is planned to write a raw schema with `_loaded_at` and `_source_sha256` columns.

## Decision
Use option 3. The cost is one extra script. The loader is planned, and freshness checks are planned to use its columns.
