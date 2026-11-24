import json
import shutil
from pathlib import Path

import duckdb

from .dbt_helpers import copy_project, failed, run_dbt
from .test_trial_balance import INCOME, SHEET, rows, whole

INCOME_MODEL = "rpt_income_statement_monthly"
SHEET_MODEL = "rpt_balance_sheet_monthly"


def broken_run(
    built: dict[str, Path], tmp_path: Path, model: str, old: str, new: str
) -> dict[str, str]:
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    project = copy_project(tmp_path / "project")
    path = project / "models" / "marts" / f"{model}.sql"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")
    run = run_dbt(f"run --select {model}", db, tmp_path, project)
    assert run["exit"] == "0"
    return run_dbt("test --select test_type:singular", db, tmp_path, project)


def test_statement_tests_pass_on_clean_data(built: dict[str, Path]) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert failed(results) == []
    for name in (SHEET, INCOME):
        assert results[name] == "pass"
    for name in (SHEET_MODEL, INCOME_MODEL):
        assert results[name] == "success"


def test_income_statement_rows_are_the_income_accounts_by_period(
    built: dict[str, Path],
) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), "
        f"(SELECT count(*) FROM dim_account WHERE statement = 'INCOME_STATEMENT') * "
        f"(SELECT count(*) FROM dim_date WHERE is_month_end) FROM {INCOME_MODEL}",
    )
    assert got[0][0] == got[0][1]
    assert whole(got[0][0]) > 0


def test_income_statement_totals_match_the_journal(built: dict[str, Path]) -> None:
    got = rows(
        built["db"],
        f"SELECT "
        f"(SELECT sum(amount_cents) FROM {INCOME_MODEL} "
        f"WHERE report_section = 'REVENUE'), "
        f"(SELECT sum(l.credit_cents - l.debit_cents) FROM raw.journal_lines l "
        f"JOIN dim_account a ON a.account_id = l.account_id "
        f"WHERE a.account_type = 'REVENUE'), "
        f"(SELECT sum(amount_cents) FROM {INCOME_MODEL} "
        f"WHERE report_section = 'EXPENSES'), "
        f"(SELECT sum(l.debit_cents - l.credit_cents) FROM raw.journal_lines l "
        f"JOIN dim_account a ON a.account_id = l.account_id "
        f"WHERE a.account_type = 'EXPENSE')",
    )
    assert got[0][0] == got[0][1]
    assert got[0][2] == got[0][3]
    assert got[0][0] != 0
    assert got[0][2] != 0


def test_balance_sheet_balances_in_every_period(built: dict[str, Path]) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), sum(CASE WHEN assets <> claims THEN 1 ELSE 0 END) FROM ("
        f"SELECT period, "
        f"sum(CASE WHEN report_section = 'ASSETS' THEN amount_cents ELSE 0 END) "
        f"AS assets, "
        f"sum(CASE WHEN report_section <> 'ASSETS' THEN amount_cents ELSE 0 END) "
        f"AS claims FROM {SHEET_MODEL} GROUP BY period)",
    )
    assert whole(got[0][0]) > 0
    assert got[0][1] == 0


def test_balance_sheet_has_one_earnings_row_per_period(
    built: dict[str, Path],
) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), (SELECT count(*) FROM dim_date WHERE is_month_end) "
        f"FROM {SHEET_MODEL} WHERE account_id = 'NET_INCOME_TO_DATE'",
    )
    assert got[0][0] == got[0][1]
    assert whole(got[0][0]) > 0


def test_unbalanced_entry_unbalances_the_balance_sheet(
    fresh: Path, tmp_path: Path
) -> None:
    first = "(SELECT min(line_id) FROM raw.journal_lines)"
    con = duckdb.connect(str(fresh))
    con.execute(
        f"UPDATE raw.journal_lines SET debit_cents = debit_cents + 100 "
        f"WHERE line_id = {first} AND debit_cents > 0"
    )
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert SHEET in failed(results)


def test_sheet_test_fails_when_the_earnings_row_is_dropped(
    built: dict[str, Path], tmp_path: Path
) -> None:
    results = broken_run(
        built,
        tmp_path,
        SHEET_MODEL,
        "select * from earnings",
        "select * from earnings where 1 = 0",
    )
    assert SHEET in failed(results)
    assert INCOME in failed(results)


def test_sheet_test_fails_when_liabilities_have_the_wrong_sign(
    built: dict[str, Path], tmp_path: Path
) -> None:
    results = broken_run(
        built,
        tmp_path,
        SHEET_MODEL,
        "when 'ASSET' then trial.closing_net_debit_cents",
        "when 'LIABILITY' then trial.closing_net_debit_cents",
    )
    assert failed(results) == [SHEET]


def test_income_tie_fails_when_revenue_has_the_wrong_sign(
    built: dict[str, Path], tmp_path: Path
) -> None:
    results = broken_run(
        built,
        tmp_path,
        INCOME_MODEL,
        "when 'REVENUE' then trial.credit_cents - trial.debit_cents",
        "when 'REVENUE' then trial.debit_cents - trial.credit_cents",
    )
    assert failed(results) == [INCOME]
