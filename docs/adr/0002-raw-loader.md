# 0002 Raw layer loaded by a script

Status: accepted

## Problem
Source freshness and lineage need a load time and a source hash on each raw row.

## Options
1. dbt seeds, CSV files kept in the repo and loaded by `dbt seed`.
2. External CSV files declared as dbt sources.
3. A small Python loader that writes a raw schema with `_loaded_at` and `_source_sha256` columns.

## Decision
Use option 3. The cost is one extra script. The loader is built in scripts/load_raw.py. Freshness checks use its columns (built, see models/staging/_sources.yml).
