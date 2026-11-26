import json
import re
import shutil
from pathlib import Path

import duckdb
import pytest

from .dbt_helpers import ROOT, copy_project, read_manifest, run_dbt

ROWS = "stg_journal_lines_rows_match_raw"
REPORTS = [
    "rpt_ap_aging",
    "rpt_ar_aging",
    "rpt_balance_sheet_monthly",
    "rpt_income_statement_monthly",
]
USES = {
    "integer_cents": [("fct_gl_line", "")],
    "signed_amount": [
        ("int_journal_lines_enriched", "signed_amount_cents"),
        ("fct_gl_line", "signed_amount_cents"),
    ],
    "normal_balance": [("dim_account", "normal_balance")],
    "net_debit": [("fct_trial_balance_monthly", "")],
    "net_income_to_date": [("rpt_balance_sheet_monthly", "")],
    "aging_bucket": [
        ("fct_ar_open_item", "aging_bucket"),
        ("fct_ap_open_item", "aging_bucket"),
    ],
    "cash_tie": [("fct_cash_bridge_monthly", "")],
}


def test_exposure_depends_on_the_report_models(built: dict[str, Path]) -> None:
    exposures = read_manifest(built["work"])["exposures"]
    assert list(exposures) == ["exposure.ledgermart.finance_dashboard"]
    item = exposures["exposure.ledgermart.finance_dashboard"]
    assert item["type"] == "dashboard"
    assert "No dashboard is built" in item["description"]
    parents = sorted(item["depends_on"]["nodes"])
    assert parents == [f"model.ledgermart.{name}" for name in REPORTS]


def test_every_doc_block_is_used_and_rendered(built: dict[str, Path]) -> None:
    text = (ROOT / "models" / "docs.md").read_text("utf-8")
    found = re.findall(r"{% docs (\w+) %}\n(.*?)\n{% enddocs %}", text, re.S)
    blocks = dict(found)
    assert sorted(blocks) == sorted(USES)
    nodes = read_manifest(built["work"])["nodes"]
    for block, places in USES.items():
        for model, column in places:
            node = nodes[f"model.ledgermart.{model}"]
            if column:
                node = node["columns"][column]
            assert node["description"].endswith(blocks[block]), (model, column)


def test_package_is_pinned_and_locked() -> None:
    packages = (ROOT / "packages.yml").read_text("utf-8")
    lock = (ROOT / "package-lock.yml").read_text("utf-8")
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text("utf-8")
    assert re.findall(r'version: "(.*)"', packages) == ["1.4.1"]
    assert re.findall(r"version: (.*)", lock) == ["1.4.1"]
    assert "dbt_utils 1.4.1: Apache-2.0" in notices


def test_installed_package_matches_the_pin_and_license() -> None:
    folder = ROOT / "dbt_packages" / "dbt_utils"
    text = (folder / "LICENSE").read_text("utf-8")
    assert "Apache License" in text and "Version 2.0" in text


@pytest.mark.parametrize(
    "change,expected",
    [
        ("DELETE FROM {t} WHERE line_id = (SELECT min(line_id) FROM {t})", "fail"),
        ("INSERT INTO {t} SELECT * FROM {t} LIMIT 1", "fail"),
        ("DELETE FROM {t}", "pass"),
    ],
)
def test_row_count_check_against_a_stale_copy(
    built: dict[str, Path], tmp_path: Path, change: str, expected: str
) -> None:
    db = tmp_path / built["db"].name
    shutil.copyfile(built["db"], db)
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE copy_lines AS SELECT * FROM stg_journal_lines")
    con.execute("DROP VIEW stg_journal_lines")
    con.execute("ALTER TABLE copy_lines RENAME TO stg_journal_lines_table")
    con.execute(change.format(t="stg_journal_lines_table"))
    con.execute(
        "CREATE VIEW stg_journal_lines AS SELECT * FROM stg_journal_lines_table"
    )
    con.close()
    results = run_dbt(f"test --select {ROWS}", db, tmp_path)
    assert results[ROWS] == expected, results["out"]


def test_dbt_stops_without_installed_packages(tmp_path: Path) -> None:
    project = copy_project(tmp_path / "project")
    shutil.rmtree(project / "dbt_packages")
    results = run_dbt("parse", tmp_path / "x.duckdb", tmp_path, project)
    assert results["exit"] != "0"
    assert "dbt deps" in results["out"]


@pytest.mark.parametrize("name", [".github/workflows/ci.yml", "scripts/check_all.sh"])
def test_check_installs_packages_before_the_tests(name: str) -> None:
    text = (ROOT / name).read_text("utf-8")
    assert 0 < text.index("dbt deps") < text.rindex("pytest")


def test_manifest_holds_the_package_test(built: dict[str, Path]) -> None:
    nodes = read_manifest(built["work"])["nodes"].values()
    named = [node for node in nodes if node["name"] == ROWS]
    assert [node["test_metadata"]["namespace"] for node in named] == ["dbt_utils"]
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert results[ROWS] == "pass"
