import argparse
import platform
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import duckdb

from ledgermart_dbt.benchmark import REPORTS, RUNS_MAX, measure, table
from ledgermart_dbt.loader import load_raw
from ledgermart_dbt.pipeline import path_arg

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "benchmark.md"
SEED = 1
CASES = ["1:small", "12:small", "12:large", "36:large"]
FIRST = (
    "Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan.\n\n"
    "This file is written by `python scripts/benchmark.py`. The text outside the "
    "tables is part of the script, so a rerun keeps it. A note marked as "
    "added by hand is not.\n"
)
COMMANDS = """
## Commands

1. `uv venv .venv`
2. `uv pip install --python .venv/bin/python -e ".[dev,dbt]"`
3. `. .venv/bin/activate && dbt deps`
4. `{run}`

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
"""
READING = """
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
"""


def make_raw(work: Path, months: int, size: str) -> tuple[Path, int]:
    name = f"{months}{size}"
    source = work / f"source{name}"
    command = [sys.executable, "-P", "-m", "synthbiz", "generate"]
    command += ["--seed", str(SEED), "--months", str(months)]
    command += ["--size", size, "--out", str(source)]
    subprocess.run(command, check=True, capture_output=True)
    raw = work / f"raw{name}.duckdb"
    load_raw(source, raw)
    con = duckdb.connect(str(raw), read_only=True)
    row = con.execute("select count(*) from raw.journal_lines").fetchone()
    con.close()
    assert row is not None
    return raw, int(row[0])


def machine() -> str:
    return (
        f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"
    )


def runs_arg(text: str) -> int:
    if not re.fullmatch(r"[0-9]{1,3}", text) or not 1 <= int(text) <= RUNS_MAX:
        raise argparse.ArgumentTypeError(f"must be a whole number from 1 to {RUNS_MAX}")
    return int(text)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare layered and naive reports.")
    parser.add_argument("--cases", nargs="+", action="extend", help="months:size")
    parser.add_argument(
        "--machine", default="", help="extra text, for example the chip"
    )
    parser.add_argument("--runs", type=runs_arg, default=3, help="1 to 100")
    parser.add_argument("--out", type=path_arg, default=OUT)
    return parser


def commands(args: argparse.Namespace) -> str:
    words = ["python", "scripts/benchmark.py"]
    if args.cases:
        words += ["--cases", *args.cases]
    if args.runs != 3:
        words += ["--runs", str(args.runs)]
    if args.machine:
        words += ["--machine", args.machine]
    return COMMANDS.replace("{run}", shlex.join(words))


def cases(args: argparse.Namespace) -> list[str]:
    chosen: list[str] = args.cases or CASES
    return chosen


def main(argv: Sequence[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    parts = []
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for case in cases(args):
            months, size = case.split(":")
            raw, count = make_raw(work, int(months), size)
            results = measure(raw, work / f"run{months}{size}", args.runs)
            parts.append(table(f"{months} months, size {size}", count, results))
    names = ", ".join(report.name for report in REPORTS)
    text = (
        "# Benchmark\n\n"
        + FIRST
        + f"\nMachine: {args.machine + ', ' if args.machine else ''}{machine()}.\n"
    )
    text += f"Seed {SEED}, median of {args.runs} runs. Reports: {names}.\n"
    body = text + commands(args) + "\n## Results\n\n" + "\n".join(parts) + READING
    args.out.write_text(body, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
