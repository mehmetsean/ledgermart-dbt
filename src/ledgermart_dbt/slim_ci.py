import argparse
import json
import os
import shutil
import stat
import sys
import unicodedata
from collections.abc import Sequence
from pathlib import Path

from ledgermart_dbt.loader import (
    PATH_RULE,
    SIDE_ENDS,
    WAL_ENDS,
    bad_path,
    linked_side_files,
    names_link,
)
from ledgermart_dbt.pipeline import (
    DBT,
    ROOT,
    StepError,
    dbt_env,
    path_arg,
    run,
    shown,
)

MAX_MANIFEST = 100_000_000
SCHEMAS = ("main", "raw", "dq_failures")
CATALOGS = ("system", "temp")


class StateError(Exception):
    pass


def read_manifest(path: Path) -> bytes:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise StateError(f"manifest.json is not a regular file: {path}")
    with os.fdopen(os.open(path, flags), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise StateError(f"manifest.json is not a regular file: {path}")
        data = handle.read(MAX_MANIFEST + 1)
    if len(data) > MAX_MANIFEST:
        raise StateError(f"manifest.json is too large: {path}")
    return data


def is_manifest(parsed: object) -> bool:
    if not isinstance(parsed, dict):
        return False
    metadata = parsed.get("metadata")
    if not isinstance(metadata, dict) or not isinstance(parsed.get("nodes"), dict):
        return False
    version = metadata.get("dbt_schema_version")
    return isinstance(version, str) and "/dbt/manifest/" in version


def check_state(state: Path) -> None:
    if names_link(state):
        raise StateError(f"state folder is a link: {state}")
    if not state.exists():
        raise StateError(f"state folder not found: {state}")
    if not state.is_dir():
        raise StateError(f"state folder is not a folder: {state}")
    path = state / "manifest.json"
    if not os.path.lexists(path):
        raise StateError(f"no manifest.json in state folder: {state}")
    data = read_manifest(path)
    try:
        parsed = json.loads(data)
    except (ValueError, RecursionError):
        raise StateError(f"manifest.json is not valid JSON: {path}") from None
    if not is_manifest(parsed):
        raise StateError(f"manifest.json is not a dbt manifest: {path}")


def inside(path: Path, folder: Path) -> bool:
    return any(
        part.exists() and part.samefile(folder) for part in (path, *path.parents)
    )


def check_database(db: Path, state: Path) -> Path:
    if names_link(db) or not db.is_file():
        raise StateError(f"database is not a regular file: {db}")
    full = db.resolve()
    if inside(full, state):
        raise StateError(f"database is inside the state folder: {db}")
    if full.name.lstrip(".").split(".")[0].lower() in (*SCHEMAS, *CATALOGS):
        raise StateError(f"database name is taken by dbt or DuckDB: {db}")
    for side in linked_side_files(full):
        raise StateError(f"linked database side file: {side}")
    for end in WAL_ENDS:
        if os.path.lexists(full.with_name(full.name + end)):
            raise StateError(f"database has a {end} file, close it cleanly first: {db}")
    return full


def folded(name: str) -> str:
    decomposed = unicodedata.normalize("NFD", name)
    return unicodedata.normalize("NFD", decomposed.casefold())


def side_path(path: Path, db: Path) -> bool:
    names = {folded(db.name + end) for end in SIDE_ENDS}
    return any(
        folded(part.name) in names
        and part.parent.exists()
        and part.parent.samefile(db.parent)
        for part in (path, *path.parents)
    )


def check_out(out: Path, state: Path, db: Path) -> Path:
    if names_link(out):
        raise StateError(f"output is not a folder: {out}")
    full = out.resolve()
    if inside(full, state):
        raise StateError(f"output folder is in the state folder: {out}")
    if side_path(full, db):
        raise StateError(f"output folder is a database side file path: {out}")
    if full.exists() and not full.is_dir():
        raise StateError(f"output is not a folder: {out}")
    if full.exists() and any(full.iterdir()):
        raise StateError(f"output folder is not empty: {out}")
    return full


def check_project(project: Path) -> None:
    if not (project / "dbt_project.yml").is_file():
        raise StateError(f"no dbt_project.yml in project folder: {project}")


def check_pattern(name: str, path: Path) -> None:
    if bad_path(path.absolute()) or bad_path(path.resolve()):
        raise StateError(f"{name} {PATH_RULE}: {path}")


def slim_command(state: Path) -> list[str]:
    command = ["build", "--select", "state:modified+", "--defer"]
    return command + ["--state", str(state), "--full-refresh"]


def slim_build(state: Path, db: Path, out: Path, project: Path) -> None:
    named = {"state": state, "database": db, "output": out, "project": project}
    for name, path in named.items():
        check_pattern(name, path)
    check_state(state)
    full_db = check_database(db, state)
    full_out = check_out(out, state, full_db)
    check_project(project)
    full_out.mkdir(parents=True, exist_ok=True)
    copy = full_out / "database" / full_db.name
    copy.parent.mkdir()
    shutil.copyfile(full_db, copy)
    env = dbt_env(copy, full_out)
    env["DBT_PROJECT_DIR"] = str(project.resolve())
    try:
        run([str(DBT), *slim_command(state.resolve())], env)
    except OSError as error:
        raise StateError(f"could not start dbt: {error}") from None


def folder_arg(text: str) -> Path:
    if not text.strip():
        raise argparse.ArgumentTypeError("path must not be blank")
    return path_arg(text)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build only the changed models and their children.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--state",
        type=folder_arg,
        required=True,
        help="folder with the manifest.json of the production run",
    )
    parser.add_argument(
        "--db",
        type=folder_arg,
        required=True,
        help="the production database, only read",
    )
    parser.add_argument(
        "--out",
        type=folder_arg,
        required=True,
        help="new or empty folder for the output of this run",
    )
    parser.add_argument("--project", type=folder_arg, default=ROOT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = make_parser()
    args, extra = parser.parse_known_args(argv)
    if extra:
        parser.error(f"unrecognized arguments: {shown(' '.join(extra))}")
    try:
        slim_build(args.state, args.db, args.out, args.project)
    except (StateError, StepError) as error:
        code = error.code if isinstance(error, StepError) else 1
        print(f"slim ci failed: {shown(str(error))}", file=sys.stderr)
        return code
    except (OSError, RuntimeError, ValueError) as error:
        text = shown(str(error))
        print(f"slim ci failed: cannot use a path: {text}", file=sys.stderr)
        return 1
    return 0
