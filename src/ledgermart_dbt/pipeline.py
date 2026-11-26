import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from ledgermart_dbt.loader import PATH_RULE, bad_path, load_raw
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
OUTPUTS = [
    "source",
    "source.owner",
    "pipeline.duckdb",
    "pipeline.duckdb.wal",
    "pipeline.duckdb.tmp",
    "pipeline.duckdb.wal.checkpoint",
    "pipeline.duckdb.wal.recovery",
    "target",
    "logs",
    "site",
]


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
    command = [sys.executable, "-P", "-m", "synthbiz", "generate"]
    command += ["--seed", str(SEED)]
    return command + ["--months", str(months), "--size", size, "--out", str(out)]


def dbt_env(db: Path, work: Path) -> dict[str, str]:
    paths = [str(DBT.parent), os.environ.get("PATH", "")]
    return {
        "PATH": os.pathsep.join(path for path in paths if path),
        "LEDGERMART_DB": str(db),
        "DBT_PROJECT_DIR": str(ROOT),
        "DBT_PROFILES_DIR": str(ROOT / "profiles" / "duckdb"),
        "DBT_TARGET_PATH": str(work / "target"),
        "DBT_LOG_PATH": str(work / "logs"),
        "DBT_PARTIAL_PARSE": "false",
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    }


def run(command: list[str], env: dict[str, str]) -> None:
    code = subprocess.run(command, env=env).returncode
    if code != 0:
        text = f"command failed: {' '.join(command)}"
        raise StepError(code if code > 0 else 1, text)


def dbt(config: Config, *args: str) -> None:
    run([str(DBT), *args], dbt_env(config.db, config.work))


def marker(manifest: bytes) -> bytes:
    return hashlib.sha256(manifest).hexdigest().encode("ascii") + b"\n"


def owned(source: Path, owner: Path) -> bool:
    manifest = source / "manifest.json"
    if not owner.is_file() or not manifest.is_file():
        return False
    data = manifest.read_bytes()
    if owner.read_bytes() != marker(data):
        return False
    try:
        parsed = json.loads(data)
    except ValueError:
        return False
    return isinstance(parsed, dict) and parsed.get("synthetic") is True


def generate(config: Config) -> None:
    source = config.source
    owner = config.work / "source.owner"
    command = generate_command(source, config.months, config.size)
    if owned(source, owner):
        command.append("--force")
    run(command, dict(os.environ))
    owner.write_bytes(marker((source / "manifest.json").read_bytes()))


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
    done = f"pipeline: ok, steps: {len(chosen)}, total {total:.1f} s"
    print(done, flush=True)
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


def path_arg(text: str) -> Path:
    try:
        return Path(text).expanduser()
    except RuntimeError:
        raise argparse.ArgumentTypeError(f"unknown user in path: {text!r}") from None


def work_arg(text: str) -> Path:
    if not text.strip():
        raise argparse.ArgumentTypeError("work folder must not be blank")
    return path_arg(text)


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
        action="extend",
        choices=list(STEPS),
        help="steps to run, default all, always in pipeline order",
    )
    return parser


def file_mode(path: Path) -> int:
    try:
        return os.lstat(path).st_mode
    except FileNotFoundError:
        return 0


def stop_walk(error: OSError) -> None:
    raise error


def linked_paths(work: Path) -> list[str]:
    found = []
    for name in OUTPUTS:
        top = work / name
        mode = file_mode(top)
        if stat.S_ISLNK(mode):
            found.append(name)
        if not stat.S_ISDIR(mode):
            continue
        for folder, folders, files in os.walk(top, onerror=stop_walk):
            for item in sorted(folders + files):
                path = Path(folder) / item
                if stat.S_ISLNK(file_mode(path)):
                    found.append(str(path.relative_to(work)))
    return found


def fail(text: str) -> int:
    print(f"pipeline failed: {text}", file=sys.stderr)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        work = (args.work or Path(tempfile.gettempdir())).resolve()
        if bad_path(work):
            return fail(f"work {PATH_RULE}: {shown(str(work))}")
        if args.work is None:
            work = Path(tempfile.mkdtemp(prefix="ledgermart-", dir=work))
        work.mkdir(parents=True, exist_ok=True)
        linked = linked_paths(work)
    except (OSError, RuntimeError) as error:
        return fail(f"cannot use the work folder: {shown(str(error))}")
    if linked:
        return fail(f"linked work path: {shown(', '.join(linked))}")
    print(f"work folder: {shown(str(work))}", flush=True)
    config = Config(work, args.months, args.size)
    return run_steps(config, args.steps or list(STEPS))
