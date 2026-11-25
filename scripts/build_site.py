import argparse
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from ledgermart_dbt.loader import load_raw
from ledgermart_dbt.site import SiteError, write_site

ROOT = Path(__file__).resolve().parent.parent
DBT = Path(sys.executable).parent / "dbt"
SEED = 1
MIN_MONTHS = 1
MAX_MONTHS = 60
SIZES = ["small", "medium", "large"]
DEFAULT_MONTHS = 12
DEFAULT_SIZE = "small"


def run(command: list[str], env: dict[str, str]) -> None:
    done = subprocess.run(command, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        print(done.stdout[-3000:] + done.stderr[-3000:], file=sys.stderr)
        raise SystemExit(f"command failed: {' '.join(command)}")


def build(out: Path, months: int, size: str, work: Path) -> list[Path]:
    source = work / "source"
    run(
        [sys.executable, "-m", "synthbiz", "generate", "--seed", str(SEED)]
        + ["--months", str(months), "--size", size, "--out", str(source)],
        dict(os.environ),
    )
    db = work / "site.duckdb"
    load_raw(source, db)
    env = {
        "PATH": str(DBT.parent) + os.pathsep + os.environ.get("PATH", ""),
        "LEDGERMART_DB": str(db),
        "DBT_PROJECT_DIR": str(ROOT),
        "DBT_PROFILES_DIR": str(ROOT / "profiles" / "duckdb"),
        "DBT_TARGET_PATH": str(work / "target"),
        "DBT_LOG_PATH": str(work / "logs"),
        "DBT_PARTIAL_PARSE": "false",
    }
    run([str(DBT), "build"], env)
    run([str(DBT), "docs", "generate", "--static"], env)
    return write_site(db, out, work / "target" / "static_index.html")


def months_arg(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"months must be a whole number, got {text!r}"
        ) from None
    if not MIN_MONTHS <= value <= MAX_MONTHS:
        raise argparse.ArgumentTypeError(
            f"months must be from {MIN_MONTHS} to {MAX_MONTHS}, got {value}"
        )
    return value


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build the static docs site.")
    parser.add_argument("--out", type=Path, default=ROOT / "site")
    parser.add_argument("--months", type=months_arg, default=DEFAULT_MONTHS)
    parser.add_argument("--size", choices=SIZES, default=DEFAULT_SIZE)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    scratch = os.environ.get("TZ_SCRATCH")
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        try:
            files = build(args.out, args.months, args.size, Path(folder))
        except SiteError as error:
            raise SystemExit(f"site build failed: {error}") from None
    print(f"site written to {args.out} ({len(files)} files)")
    print(f"open {args.out / 'index.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
