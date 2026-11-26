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
    "total_credits",
    "total_debits",
]
MIN_SEMANTIC_MODELS = 5
SINGULAR_TESTS = 12
NAME = "semantic_manifest.json"


class LayerError(Exception):
    pass


def run_tool(
    bin_dir: Path, tool: str, args: list[str], project: Path, env: dict[str, str]
) -> None:
    exe = bin_dir / tool
    if not exe.is_file():
        raise LayerError(f"{tool} binary not found: {exe}")
    try:
        done = subprocess.run(
            [str(exe), *args],
            cwd=project,
            env=env,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        raise LayerError(f"{tool} could not start: {error}") from error
    if done.returncode != 0:
        raise LayerError(
            f"{tool} {args[0]} failed: stdout {done.stdout[-400:]} "
            f"stderr {done.stderr[-400:]}"
        )


def read_manifest(path: Path) -> tuple[list[str], int]:
    if not path.is_file():
        raise LayerError(f"{NAME} not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LayerError(f"{NAME} is not valid JSON: {path}: {error}") from error
    if not isinstance(data, dict):
        raise LayerError(f"{NAME} is not a JSON object: {path}")
    metrics = data.get("metrics")
    models = data.get("semantic_models")
    if not isinstance(metrics, list) or not isinstance(models, list):
        raise LayerError(f"{NAME} has no metrics list or semantic_models list: {path}")
    names = []
    for item in metrics:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise LayerError(f"{NAME} has a metric without a name: {path}")
        names.append(item["name"])
    return sorted(names), len(models)


def validate(project: Path, db: Path, bin_dir: Path | None = None) -> list[str]:
    env = dict(os.environ)
    env["LEDGERMART_DB"] = str(db)
    env["DBT_PROFILES_DIR"] = str(ROOT / "profiles" / "duckdb")
    env["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
    tools = bin_dir or Path(sys.executable).parent
    try:
        run_tool(tools, "dbt", ["parse"], project, env)
        run_tool(tools, "mf", ["validate-configs"], project, env)
        found, model_count = read_manifest(project / "target" / NAME)
    except LayerError as error:
        return [str(error)]
    if found != METRICS:
        return [f"metrics are {found}, expected {METRICS}"]
    if model_count < MIN_SEMANTIC_MODELS:
        return [
            f"{model_count} semantic models, expected at least {MIN_SEMANTIC_MODELS}"
        ]
    singular = len(list((project / "tests" / "singular").glob("*.sql")))
    if singular != SINGULAR_TESTS:
        return [f"{singular} singular tests, expected {SINGULAR_TESTS}"]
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
