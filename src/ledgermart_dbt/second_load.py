import argparse
import csv
import hashlib
import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NEW_VENDOR_ID = "V-9001"
NEW_VENDOR_NAME = "Invented Supply Co"
NOTE_NAME = "SECOND_LOAD_INVENTED.txt"
NOTE = (
    "This folder is a copy of a synthbiz output folder with an invented second\n"
    "load applied to vendors.csv. The changes are made up for the snapshot demo.\n"
    "Synthetic data. All rights reserved by Mehmet Tuzunkan.\n"
)


class SecondLoadError(Exception):
    pass


@dataclass(frozen=True)
class Change:
    vendor_id: str
    kind: str
    old: str
    new: str


def read_vendors(path: Path) -> tuple[list[str], list[list[str]]]:
    if not path.is_file():
        raise SecondLoadError("missing file vendors.csv")
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            table = list(csv.reader(handle, strict=True))
    except UnicodeDecodeError as error:
        raise SecondLoadError("vendors.csv is not valid UTF-8") from error
    except csv.Error as error:
        raise SecondLoadError(f"vendors.csv is not valid CSV: {error}") from error
    if not table:
        raise SecondLoadError("vendors.csv has no header")
    header, rows = table[0], table[1:]
    if header != ["vendor_id", "vendor_name", "category", "terms_days"]:
        raise SecondLoadError("header of vendors.csv is not the expected one")
    for number, row in enumerate(rows, start=2):
        if len(row) != 4:
            raise SecondLoadError(
                f"row {number} of vendors.csv has {len(row)} field(s)"
            )
        if not row[3].isdecimal():
            raise SecondLoadError(f"row {number} of vendors.csv has bad terms_days")
    if len(rows) < 3:
        raise SecondLoadError("vendors.csv needs at least 3 vendors")
    if any(row[0] == NEW_VENDOR_ID for row in rows):
        raise SecondLoadError(f"vendor id {NEW_VENDOR_ID} already exists")
    return header, rows


def change_rows(rows: list[list[str]]) -> tuple[list[list[str]], list[Change]]:
    out = [list(row) for row in rows]
    first, second = out[0], out[1]
    old_name = first[1]
    first[1] = f"{old_name} Group"
    old_terms = second[3]
    second[3] = str(int(old_terms) + 15)
    new = [NEW_VENDOR_ID, NEW_VENDOR_NAME, "Materials", "30"]
    out.append(new)
    changes = [
        Change(first[0], "renamed", old_name, first[1]),
        Change(second[0], "terms_days", old_terms, second[3]),
        Change(NEW_VENDOR_ID, "added", "", NEW_VENDOR_NAME),
    ]
    return out, changes


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> str:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_second_load(source: Path, dest: Path) -> list[Change]:
    for name in ("vendors.csv", "manifest.json", NOTE_NAME):
        if (source / name).is_symlink():
            raise SecondLoadError(f"{name} in the source is a symlink")
    header, rows = read_vendors(source / "vendors.csv")
    manifest_path = source / "manifest.json"
    try:
        manifest: Any = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SecondLoadError("manifest.json is not readable JSON") from error
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        raise SecondLoadError("manifest.json has no files")
    if dest.exists() or dest.is_symlink():
        raise SecondLoadError(f"destination {dest.name} already exists")
    new_rows, changes = change_rows(rows)
    try:
        shutil.copytree(source, dest, symlinks=True)
        manifest["files"]["vendors.csv"] = write_csv(
            dest / "vendors.csv", header, new_rows
        )
        manifest["invented_second_load"] = True
        text = json.dumps(manifest, indent=2) + "\n"
        (dest / "manifest.json").write_text(text, encoding="utf-8")
        (dest / NOTE_NAME).write_text(NOTE, encoding="utf-8")
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return changes


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Copy a synthbiz folder and apply an invented second vendor load."
    )
    parser.add_argument("source", type=Path, help="synthbiz output folder")
    parser.add_argument("dest", type=Path, help="new folder for the changed copy")
    args = parser.parse_args(argv)
    try:
        changes = make_second_load(args.source, args.dest)
    except (SecondLoadError, OSError) as error:
        print(f"second load failed: {error}")
        return 1
    for change in changes:
        print(f"invented change: {change.vendor_id} {change.kind}")
    return 0
