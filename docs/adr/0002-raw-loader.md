# 0002 Raw layer loaded by a script

Status: accepted

## Problem
Source freshness and lineage need a load time and a source hash on each raw row.

## Options
1. dbt seeds. They are meant for small static files, and no speed claim is made at generated sizes.
2. External CSV sources read by the adapter. Rows carry no load time.
3. A small Python loader that writes a raw schema with `_loaded_at` and `_source_sha256` columns.

## Decision
Use option 3. The cost is one extra script. The loader is planned, and freshness checks are planned to use its columns.
