import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

from .dbt_helpers import ROOT, copy_project
from .test_trial_balance import rows

BIN = Path(sys.executable).parent
SCRIPT = ROOT / "scripts" / "validate_semantic_layer.py"
METRICS = [
    "revenue",
    "operating_expense",
    "net_income",
    "open_ar",
    "open_ap",
    "ending_cash",
]
MONTHLY = {
    "revenue": "SELECT period_end, sum(amount_cents) FROM rpt_income_statement_monthly "
    "WHERE report_section = 'REVENUE' GROUP BY 1",
    "operating_expense": "SELECT period_end, sum(amount_cents) "
    "FROM rpt_income_statement_monthly "
    "WHERE report_section = 'EXPENSES' GROUP BY 1",
    "net_income": "SELECT period_end, sum(CASE WHEN report_section = 'REVENUE' "
    "THEN amount_cents ELSE -amount_cents END) "
    "FROM rpt_income_statement_monthly GROUP BY 1",
    "open_ar": "SELECT month_end, sum(open_cents) FROM rpt_ar_aging GROUP BY 1",
    "open_ap": "SELECT month_end, sum(open_cents) FROM rpt_ap_aging GROUP BY 1",
    "ending_cash": "SELECT month_end, gl_cash_cents FROM fct_cash_bridge_monthly",
}
LEDGER = {
    "revenue": "SELECT l.period_end, sum(l.credit_cents - l.debit_cents) "
    "FROM fct_gl_line l JOIN dim_account a USING (account_id) "
    "WHERE a.account_type = 'REVENUE' GROUP BY 1",
    "operating_expense": "SELECT l.period_end, sum(l.debit_cents - l.credit_cents) "
    "FROM fct_gl_line l JOIN dim_account a USING (account_id) "
    "WHERE a.account_type = 'EXPENSE' GROUP BY 1",
}


def run_tool(
    tool: str, args: list[str], project: Path, db: Path
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["LEDGERMART_DB"] = str(db)
    env["DBT_PROFILES_DIR"] = str(ROOT / "profiles" / "duckdb")
    return subprocess.run(
        [str(BIN / tool), *args],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
    )


def make_project(db: Path, folder: Path) -> Path:
    project = copy_project(folder)
    assert run_tool("dbt", ["parse"], project, db).returncode == 0
    return project


def query(project: Path, db: Path, grain: str, out: Path) -> dict[str, dict[str, int]]:
    args = ["query", "--metrics", ",".join(METRICS)]
    args += ["--group-by", f"metric_time__{grain}", "--csv", str(out)]
    assert run_tool("mf", args, project, db).returncode == 0
    with out.open(encoding="utf-8", newline="") as handle:
        table = list(csv.DictReader(handle))
    return {
        name: {row[f"metric_time__{grain}"][:7]: int(row[name]) for row in table}
        for name in METRICS
    }


def report(db: Path, sql: str) -> dict[str, int]:
    return {str(day)[:7]: int(str(value)) for day, value in rows(db, sql)}


def mismatches(got: dict[str, dict[str, int]], db: Path) -> list[str]:
    bad = []
    for name, sql in MONTHLY.items():
        expected = report(db, sql)
        assert len(expected) > 0
        if got[name] != expected:
            bad.append(name)
    return bad


@pytest.fixture(scope="module")
def layer(built: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("layer") / "project"
    return make_project(built["db"], folder)


@pytest.fixture(scope="module")
def monthly(
    layer: Path, built: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> dict[str, dict[str, int]]:
    out = tmp_path_factory.mktemp("monthly") / "out.csv"
    return query(layer, built["db"], "month", out)


def test_every_metric_equals_its_report_in_every_month(
    monthly: dict[str, dict[str, int]], built: dict[str, Path]
) -> None:
    assert mismatches(monthly, built["db"]) == []
    for name in METRICS:
        assert len(monthly[name]) >= 2


def test_revenue_and_expense_equal_the_journal_not_only_the_report(
    monthly: dict[str, dict[str, int]], built: dict[str, Path]
) -> None:
    for name, sql in LEDGER.items():
        expected = report(built["db"], sql)
        assert len(expected) > 0
        assert monthly[name] == expected


def test_cumulative_net_income_equals_the_balance_sheet_row(
    monthly: dict[str, dict[str, int]], built: dict[str, Path]
) -> None:
    sheet = report(
        built["db"],
        "SELECT period_end, amount_cents FROM rpt_balance_sheet_monthly "
        "WHERE account_id = 'NET_INCOME_TO_DATE'",
    )
    total = 0
    cumulative = {}
    for day in sorted(monthly["net_income"]):
        total += monthly["net_income"][day]
        cumulative[day] = total
    assert len(sheet) > 0
    assert cumulative == sheet


def test_net_income_is_revenue_minus_expense_in_every_month(
    monthly: dict[str, dict[str, int]],
) -> None:
    for day, value in monthly["net_income"].items():
        assert value == monthly["revenue"][day] - monthly["operating_expense"][day]


def test_year_grain_sums_flows_and_takes_the_last_balance(
    layer: Path, built: dict[str, Path], tmp_path: Path
) -> None:
    got = query(layer, built["db"], "year", tmp_path / "year.csv")
    months = report(built["db"], MONTHLY["revenue"])
    last = max(months)
    assert len(got["revenue"]) == 1
    assert list(got["revenue"].values()) == [sum(months.values())]
    for name in ("open_ar", "open_ap", "ending_cash"):
        month_values = report(built["db"], MONTHLY[name])
        assert list(got[name].values()) == [month_values[last]]


def test_validation_script_passes_on_clean_data(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(built["db"]), "--project", str(project)],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0
    assert done.stdout.strip() == "semantic layer ok: " + ", ".join(sorted(METRICS))


def edit(project: Path, name: str, old: str, new: str) -> None:
    path = project / "models" / "marts" / name
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def script(project: Path, db: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(db), "--project", str(project)],
        capture_output=True,
        text=True,
    )


def test_planted_wrong_measure_passes_validation_but_fails_the_report_tie(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    old = "case when report_section = 'REVENUE' then amount_cents else 0 end"
    edit(project, "semantic_models.yml", old, "amount_cents")
    assert script(project, built["db"]).returncode == 0
    got = query(project, built["db"], "month", tmp_path / "out.csv")
    assert mismatches(got, built["db"]) == ["revenue", "net_income"]


def test_planted_data_break_fails_the_report_tie(
    built: dict[str, Path], tmp_path: Path
) -> None:
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    con = duckdb.connect(str(db))
    con.execute(
        "UPDATE fct_ar_open_item SET open_cents = open_cents + 1 "
        "WHERE month_end = (SELECT min(month_end) FROM fct_ar_open_item) "
        "AND invoice_id = (SELECT min(invoice_id) FROM fct_ar_open_item "
        "WHERE month_end = (SELECT min(month_end) FROM fct_ar_open_item))"
    )
    con.close()
    project = make_project(db, tmp_path / "project")
    got = query(project, db, "month", tmp_path / "out.csv")
    assert mismatches(got, db) == ["open_ar"]


def test_planted_bad_column_fails_the_warehouse_validation(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    edit(project, "semantic_models.yml", "expr: open_cents", "expr: open_dollars")
    done = script(project, built["db"])
    assert done.returncode == 1
    assert "mf validate-configs failed" in done.stderr


def test_planted_unknown_measure_fails_the_parse(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    edit(project, "metrics.yml", "measure: gl_cash_cents", "measure: no_such_measure")
    done = script(project, built["db"])
    assert done.returncode == 1
    assert "dbt parse failed" in done.stderr
    assert "no_such_measure" in done.stderr or "does not exist" in done.stderr


def test_dropped_metric_fails_the_name_check(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    path = project / "models" / "marts" / "metrics.yml"
    text = path.read_text(encoding="utf-8")
    head, tail = text.split("  - name: open_ap\n")
    path.write_text(
        head + "  - name: " + tail.split("  - name: ", 1)[1], encoding="utf-8"
    )
    done = script(project, built["db"])
    assert done.returncode == 1
    assert "metrics are" in done.stderr
    assert "open_ap" not in done.stderr.split("expected")[0]
