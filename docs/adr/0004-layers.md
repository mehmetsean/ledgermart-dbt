# 0004 Staging, intermediate and mart layers

Status: accepted

## Problem
Logic such as signed amounts and open items is needed in several reports. Writing it once keeps it testable once.

## Options
1. One large query per report. Few files, but shared logic is repeated.
2. Layers: staging as views, intermediate as tables, marts as tables.

## Decision
Use option 2. Staging is built as views. Intermediate models are built as tables, so tests and the Python checks can query them in DuckDB. Marts do not read raw tables directly. tests/test_marts.py checks that no mart model calls source(). The cost is more files.
