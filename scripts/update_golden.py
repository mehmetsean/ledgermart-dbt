import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from ledgermart_dbt.golden import MONTHS, SEED, SIZE, collect, differences, dump
from ledgermart_dbt.loader import load_raw
from ledgermart_dbt.pipeline import path_arg

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden" / "seed1_months2_small.json"
DBT = Path(sys.executable).parent / "dbt"
STALE = "golden file is stale: run python scripts/update_golden.py"


def build(work: Path) -> Path:
    source = work / "source"
    command = [sys.executable, "-P", "-m", "synthbiz", "generate"]
    command += ["--seed", str(SEED), "--months", str(MONTHS)]
    command += ["--size", SIZE, "--out", str(source)]
    subprocess.run(command, check=True, capture_output=True)
    db = work / "golden.duckdb"
    load_raw(source, db)
    env = {
        "PATH": str(DBT.parent),
        "LEDGERMART_DB": str(db),
        "DBT_PROJECT_DIR": str(ROOT),
        "DBT_PROFILES_DIR": str(ROOT / "profiles" / "duckdb"),
        "DBT_TARGET_PATH": str(work / "target"),
        "DBT_LOG_PATH": str(work / "logs"),
        "DBT_PARTIAL_PARSE": "false",
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    }
    subprocess.run([str(DBT), "build"], env=env, check=True, capture_output=True)
    return db


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write or check the golden file.")
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    parser.add_argument("--golden", type=path_arg, default=GOLDEN)
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        data = collect(build(Path(folder)))
    if not args.check:
        args.golden.write_text(dump(data), encoding="utf-8")
        return 0
    expected = json.loads(args.golden.read_text(encoding="utf-8"))
    found = differences(expected, data)
    for line in found:
        print(line, file=sys.stderr)
    if found:
        print(STALE, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
