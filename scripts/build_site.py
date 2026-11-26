import argparse
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from ledgermart_dbt.loader import LoaderError, load_raw
from ledgermart_dbt.pipeline import (
    DBT,
    DEFAULT_MONTHS,
    DEFAULT_SIZE,
    SIZES,
    dbt_env,
    generate_command,
    months_arg,
    path_arg,
)
from ledgermart_dbt.site import SiteError, write_site

ROOT = Path(__file__).resolve().parent.parent


def run(command: list[str], env: dict[str, str]) -> None:
    done = subprocess.run(command, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        print(done.stdout[-3000:] + done.stderr[-3000:], file=sys.stderr)
        raise SystemExit(f"command failed: {' '.join(command)}")


def build(out: Path, months: int, size: str, work: Path) -> list[Path]:
    source = work / "source"
    run(generate_command(source, months, size), dict(os.environ))
    db = work / "site.duckdb"
    load_raw(source, db)
    env = dbt_env(db, work)
    run([str(DBT), "build"], env)
    run([str(DBT), "docs", "generate", "--static"], env)
    return write_site(db, out, work / "target" / "static_index.html")


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build the static docs site.")
    parser.add_argument("--out", type=path_arg, default=ROOT / "site")
    parser.add_argument("--months", type=months_arg, default=DEFAULT_MONTHS)
    parser.add_argument("--size", choices=SIZES, default=DEFAULT_SIZE)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        try:
            files = build(args.out, args.months, args.size, Path(folder))
        except (LoaderError, SiteError) as error:
            raise SystemExit(f"site build failed: {error}") from None
    print(f"site written to {args.out} ({len(files)} files)")
    print(f"open {args.out / 'index.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
