import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pytest

from .dbt_helpers import copy_project, failed, read_manifest, run_dbt
from .test_trial_balance import (
    ACCOUNTS,
    BALANCE,
    CASH,
    ENTRIES,
    FIRST_LINE,
    INCOME,
    MATCH,
    RANGE,
    SHEET,
    SINGULAR,
    UNBALANCE,
    UNKNOWN,
    rows,
    whole,
)

AR_TIE = "assert_ar_open_items_tie_to_control_account"
AP_TIE = "assert_ap_open_items_tie_to_control_account"
AR_REPORT = "assert_ar_aging_ties_to_open_items"
AP_REPORT = "assert_ap_aging_ties_to_open_items"
RESULTS = ["pass", "fail", "warn", "error", "skipped"]


@dataclass
class Mutation:
    test: str
    sql: str = ""
    model: str = ""
    old: str = ""
    new: str = ""
    rebuild: str = ""
    table_sql: str = ""
    key: str = ""
    planted: str = ""
    also: tuple[str, ...] = ()
    name: str = ""

    @property
    def label(self) -> str:
        return self.name or self.test

    @property
    def expected_failures(self) -> list[str]:
        return sorted({self.test, *self.also})


def settlement(table: str, column: str) -> str:
    return (
        f"DELETE FROM raw.{table} WHERE {column} = "
        f"(SELECT min({column}) FROM raw.{table})"
    )


def zero_report(kind: str) -> Mutation:
    return Mutation(
        f"assert_{kind}_aging_ties_to_open_items",
        model=f"rpt_{kind}_aging",
        old="cast(coalesce(totals.open_cents, 0) as bigint) as open_cents",
        new="cast(0 as bigint) as open_cents",
    )


TB = "fct_trial_balance_monthly"
PERIOD_MARTS = [
    "fct_gl_line",
    TB,
    "rpt_income_statement_monthly",
    "rpt_balance_sheet_monthly",
]
MONTH_END_MARTS = [
    "fct_cash_bridge_monthly",
    "fct_ar_open_item",
    "fct_ap_open_item",
    "rpt_ar_aging",
    "rpt_ap_aging",
]
RANGE_ALSO = {
    "fct_gl_line": (MATCH,),
    TB: (MATCH,),
    "rpt_income_statement_monthly": (INCOME,),
    "rpt_balance_sheet_monthly": (INCOME,),
    "fct_cash_bridge_monthly": (CASH,),
    "fct_ar_open_item": (AR_TIE, AR_REPORT),
    "fct_ap_open_item": (AP_TIE, AP_REPORT),
    "rpt_ar_aging": (AR_REPORT,),
    "rpt_ap_aging": (AP_REPORT,),
}
ABOVE = "2099-12"
BELOW = "1900-01"


def month_ends_from(day: str) -> str:
    return (
        "SELECT DISTINCT last_day(posting_date) FROM raw.journal_lines "
        f"WHERE last_day(posting_date) >= last_day({day})"
    )


def range_break(mart: str, period: str | None) -> Mutation:
    if mart in PERIOD_MARTS:
        value = "NULL" if period is None else f"'{period}'"
        change = f"UPDATE main.{mart} SET period = {value}"
    else:
        value = "NULL" if period is None else f"DATE '{period}-28'"
        change = f"UPDATE main.{mart} SET month_end = {value}"
    shown = "NULL" if period is None else f"'{period}'"
    where = {None: "null", ABOVE: "above", BELOW: "below"}[period]
    return Mutation(
        RANGE,
        table_sql=change,
        key="mart, period",
        planted=f"SELECT '{mart}', {shown}",
        also=RANGE_ALSO.get(mart, ()),
        name=f"range_{mart}_{where}",
    )


def range_breaks() -> list[Mutation]:
    found = [range_break(m, ABOVE) for m in PERIOD_MARTS + MONTH_END_MARTS]
    found.append(range_break("fct_gl_line", BELOW))
    found.append(range_break("rpt_ar_aging", BELOW))
    found.append(range_break("fct_gl_line", None))
    found.append(range_break("rpt_ar_aging", None))
    return found


MUTATIONS = [
    Mutation(
        ENTRIES,
        sql=UNBALANCE,
        key="je_id",
        planted=f"SELECT je_id FROM raw.journal_lines WHERE line_id = {FIRST_LINE}",
        also=(
            "assert_balance_sheet_balances",
            "assert_gl_cash_ties_to_bank_plus_reconciling_items",
            "assert_trial_balance_balances",
        ),
    ),
    Mutation(
        ACCOUNTS,
        sql=UNKNOWN,
        key="line_id, account_id",
        planted="SELECT line_id, '9999' FROM raw.journal_lines "
        f"WHERE line_id = {FIRST_LINE}",
        also=(
            "assert_balance_sheet_balances",
            "assert_gl_cash_ties_to_bank_plus_reconciling_items",
            "assert_trial_balance_balances",
            "assert_trial_balance_matches_gl_line",
        ),
    ),
    Mutation(
        BALANCE,
        model=TB,
        old="cast(closing_net_debit_cents as bigint) as closing_net_debit_cents",
        new="cast(closing_net_debit_cents + 1 as bigint) as closing_net_debit_cents",
        also=(CASH,),
    ),
    Mutation(
        MATCH,
        model=TB,
        old="coalesce(activity.credit_cents, 0) as credit_cents",
        new="0 as credit_cents",
        also=(CASH, BALANCE),
    ),
    Mutation(
        SHEET,
        model="rpt_balance_sheet_monthly",
        old="when 'ASSET' then trial.closing_net_debit_cents",
        new="when 'LIABILITY' then trial.closing_net_debit_cents",
    ),
    Mutation(
        INCOME,
        model="rpt_income_statement_monthly",
        old="when 'REVENUE' then trial.credit_cents - trial.debit_cents",
        new="when 'REVENUE' then trial.debit_cents - trial.credit_cents",
    ),
    Mutation(
        AR_TIE,
        sql=settlement("ar_receipts", "receipt_date"),
        key="month_end",
        planted=month_ends_from("(SELECT min(receipt_date) FROM raw.ar_receipts)"),
    ),
    Mutation(
        AP_TIE,
        sql=settlement("ap_payments", "payment_date"),
        key="month_end",
        planted=month_ends_from("(SELECT min(payment_date) FROM raw.ap_payments)"),
    ),
    zero_report("ar"),
    zero_report("ap"),
    Mutation(
        CASH,
        sql="UPDATE raw.bank_transactions SET amount_cents = amount_cents + 1 "
        "WHERE bank_txn_id = 'BK-000001'",
        key="month_end",
        planted=month_ends_from(
            "(SELECT bank_date FROM raw.bank_transactions "
            "WHERE bank_txn_id = 'BK-000001')"
        ),
    ),
    Mutation(
        RANGE,
        model="dim_date",
        old="last_day(last_day),",
        new="last_day(last_day + interval 1 month),",
        rebuild="dim_date fct_trial_balance_monthly",
        key="mart, period",
        planted="SELECT 'fct_trial_balance_monthly', strftime("
        "cast(max(period) || '-01' as date) + interval 1 month, '%Y-%m') "
        "FROM raw.journal_lines",
        name="range_dim_date_extends_the_calendar",
    ),
    *range_breaks(),
]


def plant(
    mutation: Mutation, fresh: Path, built: dict[str, Path], tmp_path: Path
) -> tuple[Path, dict[str, str]]:
    if mutation.sql:
        con = duckdb.connect(str(fresh))
        con.execute(mutation.sql)
        con.close()
        assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
        return fresh, run_dbt("test --select test_type:singular", fresh, tmp_path)
    if mutation.table_sql:
        copy = tmp_path / "copy.duckdb"
        shutil.copyfile(built["db"], copy)
        con = duckdb.connect(str(copy))
        con.execute(mutation.table_sql)
        con.close()
        return copy, run_dbt("test --select test_type:singular", copy, tmp_path)
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    project = copy_project(tmp_path / "project")
    path = project / "models" / "marts" / f"{mutation.model}.sql"
    text = path.read_text(encoding="utf-8")
    assert mutation.old in text
    path.write_text(text.replace(mutation.old, mutation.new), encoding="utf-8")
    select = mutation.rebuild or mutation.model
    run = run_dbt(f"run --select {select}", db, tmp_path, project)
    assert run["exit"] == "0"
    return db, run_dbt("test --select test_type:singular", db, tmp_path, project)


def summary(db: Path) -> dict[str, tuple[int, int]]:
    got = rows(db, "SELECT result, test_count, failed_rows FROM dq_test_summary")
    return {str(r[0]): (whole(r[1]), whole(r[2])) for r in got}


def test_every_singular_test_has_a_mutation() -> None:
    assert sorted({m.test for m in MUTATIONS}) == sorted(SINGULAR)


def stored_rows(db: Path, test: str, key: str = "*") -> list[str]:
    got = rows(db, f"SELECT {key} FROM dq_failures.{test}")
    return sorted(str(r) for r in got)


@pytest.mark.parametrize("mutation", MUTATIONS, ids=lambda m: m.label)
def test_planted_break_fails_the_test_and_stores_the_failed_rows(
    mutation: Mutation, fresh: Path, built: dict[str, Path], tmp_path: Path
) -> None:
    expected = []
    if mutation.planted:
        expected = sorted(str(r) for r in rows(built["db"], mutation.planted))
        assert expected != []
    db, results = plant(mutation, fresh, built, tmp_path)
    assert results["exit"] != "0"
    assert failed(results) == mutation.expected_failures
    stored = whole(rows(db, f"SELECT count(*) FROM dq_failures.{mutation.test}")[0][0])
    assert stored > 0
    if mutation.planted:
        assert stored_rows(db, mutation.test, mutation.key) == expected
    total = 0
    for name in failed(results):
        total += whole(rows(db, f"SELECT count(*) FROM dq_failures.{name}")[0][0])
    counts = summary(db)
    assert counts["fail"] == (len(failed(results)), total)
    assert counts["error"] == (0, 0)


def test_clean_run_passes_every_invariant_and_stores_no_rows(
    built: dict[str, Path],
) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert failed(results) == []
    for name in SINGULAR:
        assert results[name] == "pass"
        empty = rows(built["db"], f"SELECT count(*) FROM dq_failures.{name}")
        assert empty[0][0] == 0


def test_summary_counts_every_data_test_of_a_clean_build(
    built: dict[str, Path],
) -> None:
    manifest = read_manifest(built["work"])
    total = sum(1 for n in manifest["nodes"].values() if n["resource_type"] == "test")
    counts = summary(built["db"])
    assert sorted(counts) == sorted(RESULTS)
    assert counts["pass"] == (total, 0)
    assert whole(total) > 100
    for name in RESULTS[1:]:
        assert counts[name] == (0, 0)
    tables = rows(
        built["db"],
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema = 'dq_failures'",
    )
    assert tables[0][0] == total + 1


def test_summary_model_has_a_contract_and_descriptions(
    built: dict[str, Path],
) -> None:
    manifest = read_manifest(built["work"])
    node = manifest["nodes"]["model.ledgermart.dq_test_summary"]
    assert node["config"]["contract"]["enforced"] is True
    assert node["description"]
    assert sorted(node["columns"]) == ["failed_rows", "result", "test_count"]
    for column in node["columns"].values():
        assert column["description"]
        assert column["data_type"]


def test_summary_is_empty_before_any_test_has_run(fresh: Path, tmp_path: Path) -> None:
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    counts = summary(fresh)
    assert sorted(counts) == sorted(RESULTS)
    assert set(counts.values()) == {(0, 0)}


def test_a_second_test_run_replaces_the_rows_of_the_first(
    fresh: Path, tmp_path: Path
) -> None:
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    first = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert first["exit"] == "0"
    con = duckdb.connect(str(fresh))
    con.execute(UNBALANCE)
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    second = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert failed(second) != []
    got = rows(
        fresh,
        "SELECT count(*), count(DISTINCT test_name) FROM dq_failures.dq_test_results",
    )
    assert got[0][0] == got[0][1] == len(SINGULAR)
    assert summary(fresh)["pass"][0] == len(SINGULAR) - len(failed(second))


def test_skipped_tests_are_counted_when_an_earlier_test_fails(
    fresh: Path, tmp_path: Path
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(UNBALANCE)
    con.close()
    results = run_dbt("build", fresh, tmp_path)
    assert failed(results) == [ENTRIES]
    counts = summary(fresh)
    assert counts["fail"][0] == 1
    assert counts["skipped"][0] > 0
    assert counts["pass"][0] > 0
    saved = rows(fresh, "SELECT count(*) FROM dq_failures.dq_test_results")
    assert saved[0][0] == sum(count for count, _ in counts.values())


def edit_test_file(project: Path, name: str, old: str, new: str) -> None:
    path = project / "tests" / "singular" / f"{name}.sql"
    path.write_text(
        path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8"
    )


def test_a_warn_severity_test_is_counted_as_warn_with_its_stored_rows(
    fresh: Path, tmp_path: Path
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(UNBALANCE)
    con.close()
    project = copy_project(tmp_path / "project")
    edit_test_file(
        project, ENTRIES, "select\n", "{{ config(severity='warn') }}\nselect\n"
    )
    assert run_dbt("run", fresh, tmp_path, project)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path, project)
    assert results[ENTRIES] == "warn"
    assert ENTRIES not in failed(results)
    stored = whole(rows(fresh, f"SELECT count(*) FROM dq_failures.{ENTRIES}")[0][0])
    assert stored == 1
    counts = summary(fresh)
    assert counts["warn"] == (1, stored)
    assert counts["pass"][0] + counts["fail"][0] == len(SINGULAR) - 1
    assert counts["error"] == (0, 0)


def test_a_test_that_cannot_run_is_counted_as_error(
    fresh: Path, tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    edit_test_file(project, ENTRIES, "je_id,", "no_such_column,")
    assert run_dbt("run", fresh, tmp_path, project)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path, project)
    assert results[ENTRIES] == "error"
    assert failed(results) == [ENTRIES]
    counts = summary(fresh)
    assert counts["error"][0] == 1
    assert counts["pass"][0] == len(SINGULAR) - 1


def test_only_the_failure_tables_use_a_custom_schema(built: dict[str, Path]) -> None:
    manifest = read_manifest(built["work"])
    schemas: dict[str, set[str]] = {}
    for node in manifest["nodes"].values():
        if node["resource_type"] in {"model", "snapshot", "seed"}:
            schemas.setdefault(node["schema"], set()).add(node["alias"])
    assert sorted(schemas) == ["main"]
    tests = [n for n in manifest["nodes"].values() if n["resource_type"] == "test"]
    assert {n["schema"] for n in tests} == {"dq_failures"}
    found = rows(
        built["db"],
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_schema <> 'dq_failures' AND table_schema <> 'raw'",
    )
    assert {str(r[0]) for r in found} == {"main"}
    assert {str(r[1]) for r in found} == schemas["main"]
