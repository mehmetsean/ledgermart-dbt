# Benchmark

Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan.

This file is written by `python scripts/benchmark.py`. The text outside the tables is part of the script, so a rerun keeps it. A note marked as added by hand is not.

Note added by hand: the timings in the tables were recorded before the dbt_utils package was added to the project, and the benchmark was not rerun since. A rerun drops this note. Check: `git cat-file -e b90bd59:packages.yml` fails, and `git diff b90bd59 -- docs/benchmark.md` changes no table row.

Machine: Apple M4, 16 GB, Darwin arm64, Python 3.13.13.
Seed 1, median of 3 runs. Reports: trial balance, income statement, balance sheet.

## Commands

1. `uv venv .venv`
2. `uv pip install --python .venv/bin/python -e ".[dev,dbt]"`
3. `. .venv/bin/activate && dbt deps`
4. `python scripts/benchmark.py --machine 'Apple M4, 16 GB'`

Options: `--cases 1:small 12:large` picks months and synthbiz size, `--runs 5`
sets the number of runs (1 to 100), `--machine text` adds text to the machine line and
`--out path` sets the file. Set `TMPDIR` to put the temporary data on another
disk. The default cases are 1:small, 12:small, 12:large and 36:large (seed 1).

## What is timed

- dbt run: wall time of `dbt run --select +<model>` on a fresh copy of the raw
  database. It builds the whole chain behind the report and includes dbt start
  up and copying the database file. Tests are not run.
- Models only: the elapsed time dbt reports for the same run.
- Read built: `select * from <report>` on the built table.
- Naive: one self-contained query on the raw tables (see
  `src/ledgermart_dbt/benchmark.py`). It needs no build.

Before a row is timed, the script checks that the built report and the naive
query return the same rows in the same order. A difference stops the run.

## Results

### 1 months, size small, 78 journal lines

| Report | Rows | dbt run (s) | Models only (s) | Read built (s) | Naive (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| trial balance | 11 | 4.657 | 0.397 | 0.0140 | 0.0182 |
| income statement | 6 | 4.776 | 0.402 | 0.0153 | 0.0193 |
| balance sheet | 6 | 4.312 | 0.378 | 0.0121 | 0.0148 |

### 12 months, size small, 1432 journal lines

| Report | Rows | dbt run (s) | Models only (s) | Read built (s) | Naive (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| trial balance | 132 | 3.940 | 0.342 | 0.0119 | 0.0185 |
| income statement | 72 | 4.190 | 0.304 | 0.0085 | 0.0140 |
| balance sheet | 72 | 3.287 | 0.293 | 0.0099 | 0.0201 |

### 12 months, size large, 10012 journal lines

| Report | Rows | dbt run (s) | Models only (s) | Read built (s) | Naive (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| trial balance | 143 | 4.179 | 0.378 | 0.0171 | 0.0208 |
| income statement | 78 | 4.300 | 0.376 | 0.0145 | 0.0169 |
| balance sheet | 78 | 3.794 | 0.320 | 0.0121 | 0.0156 |

### 36 months, size large, 30814 journal lines

| Report | Rows | dbt run (s) | Models only (s) | Read built (s) | Naive (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| trial balance | 407 | 5.748 | 0.575 | 0.0129 | 0.0275 |
| income statement | 222 | 4.547 | 0.407 | 0.0130 | 0.0191 |
| balance sheet | 222 | 4.668 | 0.524 | 0.0153 | 0.0235 |

## Reading

- A fresh layered build is slower than the naive query at every size tried.
  The build pays for dbt start up and for writing tables. The naive query
  only reads. This is the cost of the layers, and it was measured.
- Reading a table that is already built and running the naive query are both
  in the range of 8 to 30 ms here. The gap is at most about 15 ms in the run
  recorded in this file. Which one is faster can change between runs, and no
  significance test was run.
- The largest case has about thirty thousand journal lines. Across 78 to
  30814 lines the dbt run stays within about 3 to 6 s and the naive query
  within about 10 to 30 ms. Fixed costs dominate, so the growth with size is
  not visible. No size was found where the naive query gets slow.
- The layers are not a speed claim. They are for shared logic that is written
  once, tested once and reused by every report (see ADR 0004 and ADR 0015).
- One machine, one seed, three runs. Numbers from another machine can differ.

## Complexity claims

| Claim | Status |
| --- | --- |
| Staging is a scan, O(N) | not measured |
| Entry totals are one hash aggregate, O(N) | not measured |
| Trial balance is O(A P log P) for A accounts and P periods | not measured |
| Layered and naive reports return equal rows | measured, every row above |
| A fresh layered build is slower than the naive query at these sizes | measured |
