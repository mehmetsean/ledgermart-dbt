import argparse
import csv
import hashlib
import json
import os
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

SQL_TYPES = {"string": "VARCHAR", "integer": "BIGINT", "date": "DATE"}
NAME = re.compile(r"[a-z][a-z0-9_]*")
PATH_CHARS = "*?[]#\\"
PATH_RULE = "path must not contain * ? [ ] # or a backslash"
WAL_ENDS = (".wal", ".wal.checkpoint", ".wal.recovery")
SIDE_ENDS = (*WAL_ENDS, ".tmp")


class LoaderError(Exception):
    pass


def bad_path(path: Path) -> bool:
    return any(char in str(path) for char in PATH_CHARS)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise LoaderError(f"missing file {path.name}")
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LoaderError(f"{path.name} is not valid JSON") from error
    if not isinstance(data, dict):
        raise LoaderError(f"{path.name} must hold a JSON object")
    return data


def check_name(name: str) -> str:
    if not NAME.fullmatch(name):
        raise LoaderError(f"bad name in schema: {name!r}")
    return name


def check_csv(path: Path, expected: list[str]) -> None:
    name = path.name
    want = len(expected)
    seen = 0
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            for number, row in enumerate(csv.reader(handle), start=1):
                seen = number
                if number == 1 and row != expected:
                    raise LoaderError(f"header of {name} does not match schema.json")
                if len(row) != want:
                    count = len(row)
                    raise LoaderError(
                        f"row {number} of {name} has {count} field(s), expected {want}"
                    )
    except UnicodeDecodeError as error:
        raise LoaderError(f"{name} is not valid UTF-8") from error
    except csv.Error as error:
        raise LoaderError(f"{name} is not valid CSV: {error}") from error
    if seen == 0:
        raise LoaderError(f"header of {name} does not match schema.json")


def verify_sources(
    source_dir: Path, schema: dict[str, Any], manifest: dict[str, Any]
) -> dict[str, str]:
    hashes: dict[str, str] = {}
    if not isinstance(schema.get("tables"), dict) or not schema["tables"]:
        raise LoaderError("schema.json has no tables")
    if not isinstance(manifest.get("files"), dict):
        raise LoaderError("manifest.json has no files")
    files: dict[str, str] = manifest["files"]
    for table, spec in schema["tables"].items():
        check_name(table)
        if not isinstance(spec, dict) or not isinstance(spec.get("columns"), list):
            raise LoaderError(f"table {table} must have a list of columns")
        for column in spec["columns"]:
            if not isinstance(column, dict):
                raise LoaderError(f"column in {table} must be a JSON object")
            if not isinstance(column.get("name"), str):
                raise LoaderError(f"column name in {table} must be a string")
        names = [column["name"] for column in spec["columns"]]
        if not names:
            raise LoaderError(f"no columns for {table}")
        if len(set(names)) != len(names):
            raise LoaderError(f"duplicate column name in {table}")
        for column in spec["columns"]:
            check_name(column["name"])
            if not isinstance(column["type"], str) or column["type"] not in SQL_TYPES:
                raise LoaderError(f"unsupported type {column['type']} in {table}")
        name = f"{table}.csv"
        path = source_dir / name
        if not path.is_file():
            raise LoaderError(f"missing file {name}")
        if name not in files:
            raise LoaderError(f"{name} is not in the manifest")
        actual = file_sha256(path)
        if actual != files[name]:
            raise LoaderError(
                f"sha256 mismatch for {name}: manifest {files[name]}, file {actual}"
            )
        expected = [column["name"] for column in spec["columns"]]
        check_csv(path, expected)
        hashes[table] = actual
    return hashes


def select_sql(table: str, spec: dict[str, Any]) -> str:
    parts = []
    for column in spec["columns"]:
        name = column["name"]
        sql_type = SQL_TYPES[column["type"]]
        value = f'"{name}"'
        if sql_type == "BIGINT":
            bad = f"error('not an integer in {table}.{name}')"
            test = f"{value} IS NULL OR regexp_full_match({value}, '-?[0-9]+')"
            value = f"CASE WHEN {test} THEN {value} ELSE {bad} END"
        parts.append(f'CAST({value} AS {sql_type}) AS "{name}"')
    parts.append("CAST(? AS TIMESTAMP) AS _loaded_at")
    parts.append("CAST(? AS VARCHAR) AS _source_sha256")
    return ", ".join(parts)


def names_link(path: Path) -> bool:
    return path.is_symlink() or Path(os.path.normpath(path)).is_symlink()


def linked_side_files(db: Path) -> list[Path]:
    found: list[Path] = []
    for end in SIDE_ENDS:
        side = db.with_name(db.name + end)
        if side.is_symlink():
            found.append(side)
        elif side.is_dir():
            found += sorted(path for path in side.rglob("*") if path.is_symlink())
    return found


def load_raw(
    source_dir: Path, db_path: Path, loaded_at: datetime | None = None
) -> dict[str, int]:
    source_dir = source_dir.resolve()
    db_path = db_path.resolve()
    for path in (source_dir, db_path):
        if bad_path(path):
            raise LoaderError(f"{PATH_RULE}: {ascii(str(path))[:500]}")
    for side in linked_side_files(db_path):
        text = ascii(str(side))[:500]
        raise LoaderError(f"linked database side file: {text}")
    schema = read_json(source_dir / "schema.json")
    manifest = read_json(source_dir / "manifest.json")
    try:
        hashes = verify_sources(source_dir, schema, manifest)
    except (KeyError, TypeError) as error:
        raise LoaderError(f"schema.json is missing {error}") from error
    moment = loaded_at or datetime.now(UTC)
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC).replace(tzinfo=None)
    stamp = moment
    counts: dict[str, int] = {}
    db_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        con = duckdb.connect(str(db_path))
    except duckdb.Error as error:
        raise LoaderError(f"could not open database: {error}") from error
    con.execute("BEGIN")
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS raw")
        for table, spec in schema["tables"].items():
            csv_path = str(source_dir / f"{table}.csv")
            sql = (
                f"CREATE OR REPLACE TABLE raw.{table} AS "
                f"SELECT {select_sql(table, spec)} "
                "FROM read_csv(?, header = true, all_varchar = true, "
                "hive_partitioning = false)"
            )
            try:
                con.execute(sql, [stamp, hashes[table], csv_path])
            except duckdb.Error as error:
                raise LoaderError(f"could not load {table}: {error}") from error
            row = con.execute(f"SELECT count(*) FROM raw.{table}").fetchone()
            counts[table] = int(row[0]) if row else 0
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()
    return counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load synthbiz CSV files to DuckDB.")
    parser.add_argument("source", type=Path, help="synthbiz output folder")
    parser.add_argument("db", type=Path, help="DuckDB file to write")
    args = parser.parse_args(argv)
    try:
        counts = load_raw(args.source, args.db)
    except LoaderError as error:
        print(f"load failed: {error}")
        return 1
    for table, rows in counts.items():
        print(f"raw.{table}: {rows} rows")
    return 0
