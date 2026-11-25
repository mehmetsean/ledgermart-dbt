"""Validate the semantic layer against a built DuckDB file."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
METRICS = [
    "ending_cash",
    "net_income",
    "open_ap",
    "open_ar",
    "operating_expense",
    "revenue",
]


def validate(project: Path, db: Path) -> list[str]:
    env = dict(os.environ)
    env["LEDGERMART_DB"] = str(db)
    env["DBT_PROFILES_DIR"] = str(ROOT / "profiles" / "duckdb")
    bin_dir = Path(sys.executable).parent
    for tool, args in (("dbt", ["parse"]), ("mf", ["validate-configs"])):
        done = subprocess.run(
            [str(bin_dir / tool), *args],
            cwd=project,
            env=env,
            capture_output=True,
            text=True,
        )
        if done.returncode != 0:
            return [f"{tool} {args[0]} failed: " + done.stdout[-400:]]
    path = project / "target" / "semantic_manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    found = sorted(item["name"] for item in manifest["metrics"])
    if found != METRICS:
        return [f"metrics are {found}, expected {METRICS}"]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db", type=Path, help="DuckDB file with the built models")
    parser.add_argument("--project", type=Path, default=ROOT)
    args = parser.parse_args()
    problems = validate(args.project, args.db)
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print("semantic layer ok: " + ", ".join(METRICS))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
