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
MUTATIONS = [
    Mutation(ENTRIES, sql=UNBALANCE),
    Mutation(ACCOUNTS, sql=UNKNOWN),
    Mutation(
        BALANCE,
        model=TB,
        old="cast(closing_net_debit_cents as bigint) as closing_net_debit_cents",
        new="cast(closing_net_debit_cents + 1 as bigint) as closing_net_debit_cents",
    ),
    Mutation(
        MATCH,
        model=TB,
        old="coalesce(activity.credit_cents, 0) as credit_cents",
        new="0 as credit_cents",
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
    Mutation(AR_TIE, sql=settlement("ar_receipts", "receipt_date")),
    Mutation(AP_TIE, sql=settlement("ap_payments", "payment_date")),
    zero_report("ar"),
    zero_report("ap"),
    Mutation(
        CASH,
        sql="UPDATE raw.bank_transactions SET amount_cents = amount_cents + 1 "
        "WHERE bank_txn_id = 'BK-000001'",
    ),
    Mutation(
        RANGE,
        model="dim_date",
        old="last_day(last_day),",
        new="last_day(last_day + interval 1 month),",
        rebuild="dim_date fct_trial_balance_monthly",
    ),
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
    assert sorted(m.test for m in MUTATIONS) == sorted(SINGULAR)


@pytest.mark.parametrize("mutation", MUTATIONS, ids=lambda m: m.test)
def test_planted_break_fails_the_test_and_stores_the_failed_rows(
    mutation: Mutation, fresh: Path, built: dict[str, Path], tmp_path: Path
) -> None:
    db, results = plant(mutation, fresh, built, tmp_path)
    assert results["exit"] != "0"
    assert mutation.test in failed(results)
    stored = rows(db, f"SELECT count(*) FROM audit.{mutation.test}")
    assert whole(stored[0][0]) > 0
    counts = summary(db)
    assert counts["fail"][0] == len(failed(results))
    assert counts["fail"][1] >= whole(stored[0][0])
    assert counts["error"] == (0, 0)


def test_clean_run_passes_every_invariant_and_stores_no_rows(
    built: dict[str, Path],
) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert failed(results) == []
    for name in SINGULAR:
        assert results[name] == "pass"
        empty = rows(built["db"], f"SELECT count(*) FROM audit.{name}")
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
    audit = rows(
        built["db"],
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'audit'",
    )
    assert audit[0][0] == total + 1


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
        fresh, "SELECT count(*), count(DISTINCT test_name) FROM audit.dq_test_results"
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
    saved = rows(fresh, "SELECT count(*) FROM audit.dq_test_results")
    assert saved[0][0] == sum(count for count, _ in counts.values())
