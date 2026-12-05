import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DBT = Path(sys.executable).parent / "dbt"
TABLES = [
    "ap_invoices",
    "ap_payments",
    "ar_invoices",
    "ar_receipts",
    "bank_transactions",
    "chart_of_accounts",
    "customers",
    "journal_lines",
    "labels",
    "reconciling_items",
    "vendors",
]
MONEY = {
    "ap_invoices": "amount_cents",
    "ap_payments": "amount_cents",
    "ar_invoices": "amount_cents",
    "ar_receipts": "amount_cents",
    "bank_transactions": "amount_cents",
    "reconciling_items": "amount_cents",
    "journal_lines": "debit_cents + credit_cents",
}


def versioned_name(unique_id: str) -> str:
    parts = unique_id.split(".")
    if parts[0] == "model" and len(parts) == 4:
        return f"{parts[2]}_{parts[3]}"
    return parts[2]


def add_once(found: dict[str, Any], key: str, value: Any) -> None:
    if key in found:
        raise ValueError(f"two nodes map to the name {key}")
    found[key] = value


def models_by_name(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for node in manifest["nodes"].values():
        if node["resource_type"] == "model":
            add_once(found, versioned_name(node["unique_id"]), node)
    return found


def run_dbt(
    command: str | list[str], db: Path, work: Path, project: Path = ROOT
) -> dict[str, str]:
    env = {
        "PATH": str(DBT.parent),
        "LEDGERMART_DB": str(db),
        "DBT_PROJECT_DIR": str(project),
        "DBT_PROFILES_DIR": str(ROOT / "profiles" / "duckdb"),
        "DBT_TARGET_PATH": str(work / "target"),
        "DBT_LOG_PATH": str(work / "logs"),
        "DBT_PARTIAL_PARSE": "false",
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    }
    args = command.split() if isinstance(command, str) else command
    done = subprocess.run([str(DBT), *args], env=env, capture_output=True, text=True)
    results: dict[str, str] = {"exit": str(done.returncode), "out": done.stdout}
    path = work / "target" / "run_results.json"
    if path.is_file():
        for item in json.loads(path.read_text(encoding="utf-8"))["results"]:
            parts = item["unique_id"].split(".")
            if parts[0] == "unit_test":
                key = "unit:" + parts[3]
            else:
                key = versioned_name(item["unique_id"])
            add_once(results, key, item["status"])
    return results


def failed(results: dict[str, str]) -> list[str]:
    bad = {"fail", "error"}
    return sorted(name for name, status in results.items() if status in bad)


def whole(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"expected an int, got {type(value).__name__}")
    return value


def read_manifest(work: Path) -> dict[str, Any]:
    path = work / "target" / "manifest.json"
    manifest: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return manifest


def model_names(manifest: dict[str, Any], folder: str) -> list[str]:
    prefix = f"models/{folder}/"
    return sorted(
        name
        for name, node in models_by_name(manifest).items()
        if node["original_file_path"].startswith(prefix)
    )


def model_node(manifest: dict[str, Any], name: str) -> dict[str, Any]:
    return models_by_name(manifest)[name]


def data_test_names(manifest: dict[str, Any], folder: str) -> list[str]:
    models = set(model_names(manifest, folder))
    return sorted(
        node["name"]
        for node in manifest["nodes"].values()
        if node["resource_type"] == "test"
        and node.get("attached_node")
        and versioned_name(node["attached_node"]) in models
    )


def unit_test_names(manifest: dict[str, Any], folder: str) -> list[str]:
    prefix = f"models/{folder}/"
    return sorted(
        node["name"]
        for node in manifest["unit_tests"].values()
        if node["original_file_path"].startswith(prefix)
    )


def copy_project(target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    for name in ("models", "macros", "dbt_packages"):
        shutil.copytree(ROOT / name, target / name)
    shutil.copytree(ROOT / "tests" / "singular", target / "tests" / "singular")
    for name in ("dbt_project.yml", "packages.yml", "package-lock.yml"):
        shutil.copy(ROOT / name, target / name)
    return target
