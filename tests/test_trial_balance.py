import json
import shutil
from pathlib import Path

import duckdb
import pytest

from .dbt_helpers import ROOT, copy_project, failed, run_dbt

ENTRIES = "assert_every_entry_balances"
BALANCE = "assert_trial_balance_balances"
ACCOUNTS = "assert_no_line_has_an_unknown_account"
MATCH = "assert_trial_balance_matches_gl_line"
SHEET = "assert_balance_sheet_balances"
INCOME = "assert_net_income_ties_to_balance_sheet"
CASH = "assert_gl_cash_ties_to_bank_plus_reconciling_items"
RANGE = "assert_no_mart_period_is_outside_the_journal_range"
SINGULAR = [
    ENTRIES,
    BALANCE,
    ACCOUNTS,
    MATCH,
    SHEET,
    INCOME,
    "assert_ar_open_items_tie_to_control_account",
    "assert_ap_open_items_tie_to_control_account",
    "assert_ar_aging_ties_to_open_items",
    "assert_ap_aging_ties_to_open_items",
    CASH,
    RANGE,
]
FIRST_LINE = "(SELECT min(line_id) FROM raw.journal_lines)"


def rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    out = con.execute(sql).fetchall()
    con.close()
    return out


def whole(value: object) -> int:
    assert isinstance(value, int)
    return value


def test_singular_tests_pass_on_clean_data(built: dict[str, Path]) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert failed(results) == []
    for name in SINGULAR:
        assert results[name] == "pass"


def test_every_singular_test_has_a_file() -> None:
    names = sorted(path.stem for path in (ROOT / "tests" / "singular").glob("*.sql"))
    assert names == sorted(SINGULAR)


def test_trial_balance_grid_has_every_account_and_month(
    built: dict[str, Path],
) -> None:
    db = built["db"]
    got = rows(
        db,
        "SELECT count(*), "
        "(SELECT count(*) FROM dim_account) * "
        "(SELECT count(*) FROM dim_date WHERE is_month_end) "
        "FROM fct_trial_balance_monthly",
    )
    assert got[0][0] == got[0][1]
    assert whole(got[0][0]) > 0


def test_trial_balance_sums_match_the_journal(built: dict[str, Path]) -> None:
    db = built["db"]
    got = rows(
        db,
        "SELECT sum(debit_cents), sum(credit_cents) FROM fct_trial_balance_monthly",
    )
    found = rows(db, "SELECT count(*) FROM fct_trial_balance_monthly")
    assert whole(found[0][0]) > 0
    raw = rows(db, "SELECT sum(debit_cents), sum(credit_cents) FROM raw.journal_lines")
    assert got == raw
    assert got[0][0] == got[0][1]


def test_closing_is_the_running_sum_of_the_journal(built: dict[str, Path]) -> None:
    db = built["db"]
    got = rows(
        db,
        "SELECT count(*), "
        "sum(CASE WHEN t.closing_net_debit_cents <> "
        "(SELECT coalesce(sum(l.debit_cents - l.credit_cents), 0) "
        "FROM raw.journal_lines l "
        "WHERE l.account_id = t.account_id AND l.period <= t.period) "
        "THEN 1 ELSE 0 END) "
        "FROM fct_trial_balance_monthly t",
    )
    assert whole(got[0][0]) > 0
    assert got[0][1] == 0
    first = rows(
        db,
        "SELECT count(*), "
        "sum(CASE WHEN opening_net_debit_cents <> 0 THEN 1 ELSE 0 END) "
        "FROM fct_trial_balance_monthly "
        "WHERE period = (SELECT min(period) FROM dim_date)",
    )
    assert whole(first[0][0]) > 0
    assert first[0][1] == 0


def test_opening_equals_the_previous_closing(built: dict[str, Path]) -> None:
    got = rows(
        built["db"],
        "SELECT count(*), "
        "sum(CASE WHEN t.opening_net_debit_cents <> p.closing_net_debit_cents "
        "THEN 1 ELSE 0 END) "
        "FROM fct_trial_balance_monthly t "
        "JOIN fct_trial_balance_monthly p ON p.account_id = t.account_id "
        "AND p.period_end = last_day(t.period_end - interval 1 month)",
    )
    assert whole(got[0][0]) > 0
    assert got[0][1] == 0


UNBALANCE = (
    f"UPDATE raw.journal_lines SET debit_cents = debit_cents + 100 "
    f"WHERE line_id = {FIRST_LINE} AND debit_cents > 0"
)
UNKNOWN = (
    f"UPDATE raw.journal_lines SET account_id = '9999' WHERE line_id = {FIRST_LINE}"
)


@pytest.mark.parametrize(
    ("sql", "expected"),
    [(UNBALANCE, ENTRIES), (UNKNOWN, ACCOUNTS)],
)
def test_planted_break_fails_the_matching_singular_test(
    fresh: Path, tmp_path: Path, sql: str, expected: str
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(sql)
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert results["exit"] != "0"
    assert expected in failed(results)


def test_unbalanced_entry_also_unbalances_the_trial_balance(
    fresh: Path, tmp_path: Path
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(UNBALANCE)
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert failed(results) == sorted([ENTRIES, BALANCE, SHEET, CASH])


def test_trial_balance_test_fails_when_the_model_drops_a_credit(
    built: dict[str, Path], tmp_path: Path
) -> None:
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    project = copy_project(tmp_path / "project")
    model = project / "models" / "marts" / "fct_trial_balance_monthly.sql"
    text = model.read_text(encoding="utf-8")
    old = "coalesce(activity.credit_cents, 0) as credit_cents"
    assert old in text
    model.write_text(text.replace(old, "0 as credit_cents"), encoding="utf-8")
    run = run_dbt("run --select fct_trial_balance_monthly", db, tmp_path, project)
    assert run["exit"] == "0"
    results = run_dbt("test --select test_type:singular", db, tmp_path, project)
    assert results["exit"] != "0"
    assert failed(results) == sorted([MATCH, BALANCE, CASH])


def test_trial_balance_test_fails_when_the_closing_balance_is_off(
    built: dict[str, Path], tmp_path: Path
) -> None:
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    project = copy_project(tmp_path / "project")
    model = project / "models" / "marts" / "fct_trial_balance_monthly.sql"
    text = model.read_text(encoding="utf-8")
    old = "cast(closing_net_debit_cents as bigint) as closing_net_debit_cents"
    assert old in text
    new = "cast(closing_net_debit_cents + 1 as bigint) as closing_net_debit_cents"
    model.write_text(text.replace(old, new), encoding="utf-8")
    run = run_dbt("run --select fct_trial_balance_monthly", db, tmp_path, project)
    assert run["exit"] == "0"
    results = run_dbt("test --select test_type:singular", db, tmp_path, project)
    assert failed(results) == sorted([BALANCE, CASH])


def test_unknown_account_makes_the_table_sums_differ_from_the_journal(
    fresh: Path, tmp_path: Path
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(UNKNOWN)
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    sums = "SELECT sum(debit_cents), sum(credit_cents) FROM "
    assert rows(fresh, sums + "fct_trial_balance_monthly") != rows(
        fresh, sums + "raw.journal_lines"
    )


def test_failed_entry_test_skips_the_models_built_on_the_ledger_fact(
    fresh: Path, tmp_path: Path
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(UNBALANCE)
    con.close()
    results = run_dbt("build", fresh, tmp_path)
    assert failed(results) == [ENTRIES]
    assert results["fct_trial_balance_monthly"] == "skipped"
    assert results[BALANCE] == "skipped"


def test_dropped_period_fails_the_match_test_and_the_cash_tie(
    built: dict[str, Path], tmp_path: Path
) -> None:
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    project = copy_project(tmp_path / "project")
    model = project / "models" / "marts" / "fct_trial_balance_monthly.sql"
    text = model.read_text(encoding="utf-8")
    old = "where is_month_end\n"
    assert old in text
    last = "and month_end < (select max(month_end) from {{ ref('dim_date') }})\n"
    model.write_text(
        text.replace(old, "where is_month_end\n    " + last), encoding="utf-8"
    )
    run = run_dbt("run --select fct_trial_balance_monthly", db, tmp_path, project)
    assert run["exit"] == "0"
    results = run_dbt("test --select test_type:singular", db, tmp_path, project)
    assert failed(results) == sorted([MATCH, CASH])


def test_trial_balance_test_fails_when_the_opening_balance_is_off(
    built: dict[str, Path], tmp_path: Path
) -> None:
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    project = copy_project(tmp_path / "project")
    model = project / "models" / "marts" / "fct_trial_balance_monthly.sql"
    text = model.read_text(encoding="utf-8")
    old = "cast(closing_net_debit_cents - debit_cents + credit_cents as bigint)"
    assert old in text
    new = "cast(closing_net_debit_cents - debit_cents + credit_cents + 1 as bigint)"
    model.write_text(text.replace(old, new), encoding="utf-8")
    run = run_dbt("run --select fct_trial_balance_monthly", db, tmp_path, project)
    assert run["exit"] == "0"
    results = run_dbt("test --select test_type:singular", db, tmp_path, project)
    assert failed(results) == [BALANCE]
