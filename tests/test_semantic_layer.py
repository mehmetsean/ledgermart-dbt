import csv
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import duckdb
import pytest

from .dbt_helpers import ROOT, copy_project
from .test_trial_balance import rows

BIN = Path(sys.executable).parent
SCRIPT = ROOT / "scripts" / "validate_semantic_layer.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("validate_semantic_layer", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VALIDATE = load_script()
METRICS: list[str] = VALIDATE.METRICS
CASH_CLOSING = (
    "SELECT b.period_end, sum(b.closing_net_debit_cents) "
    "FROM fct_trial_balance_monthly b JOIN dim_account a USING (account_id) "
    "WHERE a.role = 'CASH' GROUP BY 1"
)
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
    "total_debits": "SELECT period_end, sum(debit_cents) "
    "FROM fct_trial_balance_monthly GROUP BY 1",
    "total_credits": "SELECT period_end, sum(credit_cents) "
    "FROM fct_trial_balance_monthly GROUP BY 1",
}
LEDGER = {
    "revenue": "SELECT l.period_end, sum(l.credit_cents - l.debit_cents) "
    "FROM fct_gl_line l JOIN dim_account a USING (account_id) "
    "WHERE a.account_type = 'REVENUE' GROUP BY 1",
    "operating_expense": "SELECT l.period_end, sum(l.debit_cents - l.credit_cents) "
    "FROM fct_gl_line l JOIN dim_account a USING (account_id) "
    "WHERE a.account_type = 'EXPENSE' GROUP BY 1",
    "total_debits": "SELECT period_end, sum(debit_cents) FROM fct_gl_line GROUP BY 1",
    "total_credits": "SELECT period_end, sum(credit_cents) FROM fct_gl_line GROUP BY 1",
    "ending_cash": CASH_CLOSING,
}


def run_tool(
    tool: str, args: list[str], project: Path, db: Path
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["LEDGERMART_DB"] = str(db)
    env["DBT_PROFILES_DIR"] = str(ROOT / "profiles" / "duckdb")
    env["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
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
    assert sorted(MONTHLY) == sorted(METRICS)
    assert mismatches(monthly, built["db"]) == []
    for name in METRICS:
        assert len(monthly[name]) >= 2


def test_metrics_equal_the_journal_and_the_cash_account_closing_not_only_the_report(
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


def query_by(
    project: Path, db: Path, metrics: list[str], group_by: list[str], out: Path
) -> list[dict[str, str]]:
    args = ["query", "--metrics", ",".join(metrics)]
    args += ["--group-by", ",".join(group_by), "--csv", str(out)]
    assert run_tool("mf", args, project, db).returncode == 0
    with out.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_open_ar_by_aging_bucket_equals_the_aging_report(
    layer: Path, built: dict[str, Path], tmp_path: Path
) -> None:
    table = query_by(
        layer,
        built["db"],
        ["open_ar"],
        ["metric_time__month", "ar_item__aging_bucket"],
        tmp_path / "bucket.csv",
    )
    got = {
        (row["metric_time__month"][:7], row["ar_item__aging_bucket"]): int(
            row["open_ar"]
        )
        for row in table
    }
    expected = {
        (str(day)[:7], str(bucket)): int(str(value))
        for day, bucket, value in rows(
            built["db"],
            "SELECT month_end, aging_bucket, open_cents FROM rpt_ar_aging "
            "WHERE invoice_count > 0",
        )
    }
    assert len(expected) > 0
    assert len(got) == len(table)
    assert got == expected


def test_revenue_and_expense_by_report_section_equal_the_statement(
    layer: Path, built: dict[str, Path], tmp_path: Path
) -> None:
    table = query_by(
        layer,
        built["db"],
        ["revenue", "operating_expense"],
        ["income_line__report_section"],
        tmp_path / "section.csv",
    )
    got = {
        row["income_line__report_section"]: (
            int(row["revenue"]),
            int(row["operating_expense"]),
        )
        for row in table
    }
    sections = dict(
        (str(name), int(str(value)))
        for name, value in rows(
            built["db"],
            "SELECT report_section, sum(amount_cents) "
            "FROM rpt_income_statement_monthly GROUP BY 1",
        )
    )
    assert len(sections) > 0
    assert got == {
        "REVENUE": (sections["REVENUE"], 0),
        "EXPENSES": (0, sections["EXPENSES"]),
    }


def test_debits_and_credits_by_account_equal_the_journal_per_account(
    layer: Path, built: dict[str, Path], tmp_path: Path
) -> None:
    table = query_by(
        layer,
        built["db"],
        ["total_debits", "total_credits"],
        ["account"],
        tmp_path / "account.csv",
    )
    got = {
        row["account"]: (int(row["total_debits"]), int(row["total_credits"]))
        for row in table
    }
    expected = {
        str(account): (int(str(debit)), int(str(credit)))
        for account, debit, credit in rows(
            built["db"],
            "SELECT account_id, sum(debit_cents), sum(credit_cents) "
            "FROM fct_gl_line GROUP BY 1",
        )
    }
    assert len(expected) > 0
    assert len(got) == len(table)
    assert any(debit != credit for debit, credit in expected.values())
    assert got == expected


def test_open_ar_by_customer_entity_equals_the_open_items(
    layer: Path, built: dict[str, Path], tmp_path: Path
) -> None:
    table = query_by(
        layer,
        built["db"],
        ["open_ar"],
        ["metric_time__month", "ar_item__customer"],
        tmp_path / "customer.csv",
    )
    got = {
        (row["metric_time__month"][:7], row["ar_item__customer"]): int(row["open_ar"])
        for row in table
    }
    expected = {
        (str(day)[:7], str(customer)): int(str(value))
        for day, customer, value in rows(
            built["db"],
            "SELECT month_end, customer_id, sum(open_cents) "
            "FROM fct_ar_open_item GROUP BY 1, 2",
        )
    }
    assert len(expected) > 0
    assert len(got) == len(table)
    assert got == expected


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
    assert done.stdout == "semantic layer ok: " + ", ".join(METRICS) + "\n"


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
    assert done.stderr.startswith("mf validate-configs failed: stdout ")
    error = 'Binder Error: Referenced column "open_dollars" not found in FROM clause!'
    assert re.search(re.escape(error), done.stderr)


def test_planted_unknown_measure_fails_the_parse(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    edit(project, "metrics.yml", "measure: gl_cash_cents", "measure: no_such_measure")
    done = script(project, built["db"])
    assert done.returncode == 1
    assert done.stderr.startswith("dbt parse failed: stdout ")
    error = (
        "Parsing Error in metric ending_cash (models/marts/metrics.yml)\n"
        "  A semantic model having a measure `no_such_measure` does not exist "
        "but was referenced."
    )
    assert re.search(re.escape(error), done.stderr)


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
    found = [name for name in METRICS if name != "open_ap"]
    assert done.stderr == f"metrics are {found}, expected {METRICS}\n"


def fake_tools(folder: Path, dbt: str, mf: str = "exit 0") -> Path:
    folder.mkdir(parents=True)
    for name, body in (("dbt", dbt), ("mf", mf)):
        path = folder / name
        path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        path.chmod(0o755)
    return folder


def write_manifest(text: str) -> str:
    return f"mkdir -p target && printf '%s' '{text}' > target/semantic_manifest.json"


def check(project: Path, tools: Path) -> list[str]:
    result: list[str] = VALIDATE.validate(project, Path("unused.duckdb"), tools)
    return result


def test_missing_dbt_binary_is_a_clean_error(tmp_path: Path) -> None:
    tools = tmp_path / "bin"
    tools.mkdir()
    assert check(tmp_path, tools) == [f"dbt binary not found: {tools / 'dbt'}"]


def test_missing_mf_binary_is_a_clean_error(tmp_path: Path) -> None:
    tools = fake_tools(tmp_path / "bin", "exit 0")
    (tools / "mf").unlink()
    assert check(tmp_path, tools) == [f"mf binary not found: {tools / 'mf'}"]


def test_binary_that_cannot_start_is_a_clean_error(tmp_path: Path) -> None:
    tools = fake_tools(tmp_path / "bin", "exit 0")
    (tools / "dbt").write_text("not a script\n", encoding="utf-8")
    (tools / "dbt").chmod(0o755)
    problems = check(tmp_path, tools)
    assert problems == [
        f"dbt could not start: [Errno 8] Exec format error: '{tools / 'dbt'}'"
    ]


def test_failing_tool_message_carries_stdout_and_stderr(tmp_path: Path) -> None:
    tools = fake_tools(tmp_path / "bin", "echo said-out; echo said-err >&2; exit 3")
    assert check(tmp_path, tools) == [
        "dbt parse failed: stdout said-out\n stderr said-err\n"
    ]


def test_missing_manifest_is_a_clean_error(tmp_path: Path) -> None:
    tools = fake_tools(tmp_path / "bin", "exit 0")
    path = tmp_path / "target" / "semantic_manifest.json"
    assert check(tmp_path, tools) == [f"semantic_manifest.json not found: {path}"]


def test_invalid_json_manifest_is_a_clean_error(tmp_path: Path) -> None:
    tools = fake_tools(tmp_path / "bin", write_manifest("{broken"))
    path = tmp_path / "target" / "semantic_manifest.json"
    problems = check(tmp_path, tools)
    assert problems == [
        f"semantic_manifest.json is not valid JSON: {path}: "
        "Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"
    ]


def test_manifest_that_is_not_an_object_is_a_clean_error(tmp_path: Path) -> None:
    tools = fake_tools(tmp_path / "bin", write_manifest("[]"))
    path = tmp_path / "target" / "semantic_manifest.json"
    assert check(tmp_path, tools) == [
        f"semantic_manifest.json is not a JSON object: {path}"
    ]


def test_manifest_without_lists_is_a_clean_error(tmp_path: Path) -> None:
    tools = fake_tools(tmp_path / "bin", write_manifest('{"metrics": 1}'))
    path = tmp_path / "target" / "semantic_manifest.json"
    assert check(tmp_path, tools) == [
        f"semantic_manifest.json has no metrics list or semantic_models list: {path}"
    ]


def test_manifest_metric_without_a_name_is_a_clean_error(tmp_path: Path) -> None:
    text = '{"metrics": [{"label": "x"}], "semantic_models": []}'
    tools = fake_tools(tmp_path / "bin", write_manifest(text))
    path = tmp_path / "target" / "semantic_manifest.json"
    assert check(tmp_path, tools) == [
        f"semantic_manifest.json has a metric without a name: {path}"
    ]


def good_manifest(models: int) -> str:
    metrics = [{"name": name} for name in METRICS]
    return json.dumps({"metrics": metrics, "semantic_models": [{}] * models})


def project_with_singular(folder: Path, count: int) -> Path:
    (folder / "tests" / "singular").mkdir(parents=True)
    for number in range(count):
        (folder / "tests" / "singular" / f"t{number}.sql").write_text(
            "select 1 where false", encoding="utf-8"
        )
    return folder


def test_too_few_semantic_models_fail_the_count_check(tmp_path: Path) -> None:
    project = project_with_singular(tmp_path / "p", VALIDATE.SINGULAR_TESTS)
    few = VALIDATE.MIN_SEMANTIC_MODELS - 1
    tools = fake_tools(tmp_path / "bin", write_manifest(good_manifest(few)))
    assert check(project, tools) == [
        f"{few} semantic models, expected at least {VALIDATE.MIN_SEMANTIC_MODELS}"
    ]


def test_wrong_singular_test_count_fails_the_count_check(tmp_path: Path) -> None:
    wrong = VALIDATE.SINGULAR_TESTS + 1
    project = project_with_singular(tmp_path / "p", wrong)
    models = VALIDATE.MIN_SEMANTIC_MODELS
    tools = fake_tools(tmp_path / "bin", write_manifest(good_manifest(models)))
    assert check(project, tools) == [
        f"{wrong} singular tests, expected {VALIDATE.SINGULAR_TESTS}"
    ]


def test_matching_counts_pass_the_count_check(tmp_path: Path) -> None:
    project = project_with_singular(tmp_path / "p", VALIDATE.SINGULAR_TESTS)
    models = VALIDATE.MIN_SEMANTIC_MODELS
    tools = fake_tools(tmp_path / "bin", write_manifest(good_manifest(models)))
    assert check(project, tools) == []
