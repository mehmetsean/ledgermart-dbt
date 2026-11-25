import argparse
import os
import platform
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import duckdb

from ledgermart_dbt.benchmark import REPORTS, measure, table
from ledgermart_dbt.loader import load_raw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "benchmark.md"
SEED = 1
SIZE = "small"
FIRST = (
    "Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan.\n\n"
    "This file is written by `python scripts/benchmark.py`. Read the reading "
    "section in docs/adr/0015-benchmark.md before you quote a number.\n"
)


def make_raw(work: Path, months: int) -> tuple[Path, int]:
    source = work / f"source{months}"
    command = [sys.executable, "-m", "synthbiz", "generate", "--seed", str(SEED)]
    command += ["--months", str(months), "--size", SIZE, "--out", str(source)]
    subprocess.run(command, check=True, capture_output=True)
    raw = work / f"raw{months}.duckdb"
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare layered and naive reports.")
    parser.add_argument("--months", type=int, nargs="+", default=[1, 3, 6, 12])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    parts = []
    with tempfile.TemporaryDirectory(dir=os.environ.get("TZ_SCRATCH")) as folder:
        work = Path(folder)
        for months in args.months:
            raw, count = make_raw(work, months)
            results = measure(raw, work / f"run{months}", args.runs)
            parts.append(table(months, count, results))
    names = ", ".join(report.name for report in REPORTS)
    text = "# Benchmark\n\n" + FIRST + f"\nMachine: {machine()}.\n"
    text += f"Seed {SEED}, size {SIZE}, median of {args.runs} runs. Reports: {names}.\n"
    text += "Every table row passed the row for row equality check.\n\n"
    args.out.write_text(text + "\n".join(parts), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
