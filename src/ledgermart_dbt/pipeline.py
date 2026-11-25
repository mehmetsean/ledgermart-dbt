import argparse
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from ledgermart_dbt.loader import load_raw
from ledgermart_dbt.site import write_site

ROOT = Path(__file__).resolve().parent.parent.parent
DBT = Path(sys.executable).parent / "dbt"
SEED = 1
MIN_MONTHS = 1
PIPELINE_MIN_MONTHS = 2
MAX_MONTHS = 60
SIZES = ["small", "medium", "large"]
DEFAULT_MONTHS = 12
DEFAULT_SIZE = "small"
MAX_ERROR = 500
OUTPUTS = ["source", "source.owner", "pipeline.duckdb", "target", "logs", "site"]


class StepError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Config:
    work: Path
    months: int
    size: str

    @property
    def source(self) -> Path:
        return self.work / "source"

    @property
    def db(self) -> Path:
        return self.work / "pipeline.duckdb"


Step = Callable[[Config], None]


def shown(text: str) -> str:
    clean = text.encode("unicode_escape").decode("ascii")
    return clean if len(clean) <= MAX_ERROR else clean[:MAX_ERROR] + " (cut)"


def generate_command(out: Path, months: int, size: str) -> list[str]:
    command = [sys.executable, "-m", "synthbiz", "generate", "--seed", str(SEED)]
    return command + ["--months", str(months), "--size", size, "--out", str(out)]


def dbt_env(db: Path, work: Path) -> dict[str, str]:
    return {
        "PATH": str(DBT.parent) + os.pathsep + os.environ.get("PATH", ""),
        "LEDGERMART_DB": str(db),
        "DBT_PROJECT_DIR": str(ROOT),
        "DBT_PROFILES_DIR": str(ROOT / "profiles" / "duckdb"),
        "DBT_TARGET_PATH": str(work / "target"),
        "DBT_LOG_PATH": str(work / "logs"),
        "DBT_PARTIAL_PARSE": "false",
    }


def run(command: list[str], env: dict[str, str]) -> None:
    code = subprocess.run(command, env=env).returncode
    if code != 0:
        text = f"command failed: {' '.join(command)}"
        raise StepError(code if code > 0 else 1, text)


def dbt(config: Config, *args: str) -> None:
    run([str(DBT), *args], dbt_env(config.db, config.work))


def generate(config: Config) -> None:
    source = config.source
    owner = config.work / "source.owner"
    empty = not source.exists() or (source.is_dir() and not any(source.iterdir()))
    if empty:
        owner.write_text("source/ is written by run_pipeline.py\n", encoding="utf-8")
    command = generate_command(source, config.months, config.size)
    if owner.is_file():
        command.append("--force")
    run(command, dict(os.environ))


def load(config: Config) -> None:
    load_raw(config.source, config.db)


def snapshot(config: Config) -> None:
    dbt(config, "run", "--select", "stg_vendors")
    dbt(config, "snapshot")


def freshness(config: Config) -> None:
    dbt(config, "source", "freshness")


def build(config: Config) -> None:
    dbt(config, "build", "--full-refresh")


def docs(config: Config) -> None:
    dbt(config, "docs", "generate", "--static")
    html = config.work / "target" / "static_index.html"
    write_site(config.db, config.work / "site", html)


STEPS: dict[str, Step] = {
    "generate": generate,
    "load-raw": load,
    "snapshot": snapshot,
    "source-freshness": freshness,
    "build": build,
    "docs-generate": docs,
}


def run_steps(
    config: Config,
    names: Sequence[str],
    steps: Mapping[str, Step] | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> int:
    steps = STEPS if steps is None else steps
    chosen = [name for name in steps if name in names]
    began = clock()
    for name in chosen:
        start = clock()
        try:
            steps[name](config)
        except Exception as error:
            if isinstance(error, StepError):
                code, text = error.code, str(error)
            else:
                code, text = 1, f"{type(error).__name__}: {error}"
            took = clock() - start
            print(f"step {name}: failed (exit {code}) after {took:.1f} s", flush=True)
            print(f"step {name}: {shown(text)}", file=sys.stderr, flush=True)
            return code
        print(f"step {name}: ok in {clock() - start:.1f} s", flush=True)
    total = clock() - began
    print(f"pipeline: ok, steps: {len(chosen)}, total {total:.1f} s")
    return 0


def months_arg(text: str, low: int = MIN_MONTHS) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"months must be a whole number, got {text!r}"
        ) from None
    if not low <= value <= MAX_MONTHS:
        raise argparse.ArgumentTypeError(
            f"months must be from {low} to {MAX_MONTHS}, got {value}"
        )
    return value


def work_arg(text: str) -> Path:
    if not text.strip():
        raise argparse.ArgumentTypeError("work folder must not be blank")
    return Path(text)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the local data pipeline.")
    parser.add_argument(
        "--work",
        type=work_arg,
        help="folder for data and output, default a new temporary folder",
    )
    parser.add_argument(
        "--months",
        type=partial(months_arg, low=PIPELINE_MIN_MONTHS),
        default=DEFAULT_MONTHS,
    )
    parser.add_argument("--size", choices=SIZES, default=DEFAULT_SIZE)
    parser.add_argument(
        "--steps",
        nargs="+",
        choices=list(STEPS),
        default=list(STEPS),
        help="steps to run, always in pipeline order",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        work = args.work or Path(tempfile.mkdtemp(prefix="ledgermart-"))
        work = work.resolve()
        work.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError) as error:
        text = shown(str(error))
        print(f"pipeline failed: cannot use the work folder: {text}", file=sys.stderr)
        return 1
    linked = [name for name in OUTPUTS if (work / name).is_symlink()]
    if linked:
        text = ", ".join(linked)
        print(f"pipeline failed: linked work path: {text}", file=sys.stderr)
        return 1
    print(f"work folder: {shown(str(work))}", flush=True)
    return run_steps(Config(work, args.months, args.size), args.steps)
