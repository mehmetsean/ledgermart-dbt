import json
from pathlib import Path

import duckdb
import pytest

from .dbt_helpers import copy_project, failed, run_dbt
from .test_statements import broken_run
from .test_trial_balance import rows, whole

AR_TIE = "assert_ar_open_items_tie_to_control_account"
AP_TIE = "assert_ap_open_items_tie_to_control_account"
AR_REPORT = "assert_ar_aging_ties_to_open_items"
AP_REPORT = "assert_ap_aging_ties_to_open_items"
BUCKETS = {
    "CURRENT",
    "DAYS_1_30",
    "DAYS_31_60",
    "DAYS_61_90",
    "OVER_90",
    "NO_DUE_DATE",
}
SIDES = ["ar", "ap"]
SETTLEMENTS = [
    ("ar", "ar_receipts", "receipt_date"),
    ("ap", "ap_payments", "payment_date"),
]


def test_aging_models_and_tests_pass_on_clean_data(built: dict[str, Path]) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert failed(results) == []
    for name in (AR_TIE, AP_TIE, AR_REPORT, AP_REPORT):
        assert results[name] == "pass"
    for kind in SIDES:
        assert results[f"fct_{kind}_open_item"] == "success"
        assert results[f"rpt_{kind}_aging"] == "success"
        assert results[f"unit:{kind}_aging_bucket_edges"] == "pass"


@pytest.mark.parametrize("kind", SIDES)
def test_open_item_fact_matches_the_intermediate_model(
    built: dict[str, Path], kind: str
) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), "
        f"(SELECT count(*) FROM int_{kind}_open_items), "
        f"(SELECT sum(open_cents) FROM fct_{kind}_open_item), "
        f"(SELECT sum(open_cents) FROM int_{kind}_open_items) "
        f"FROM fct_{kind}_open_item",
    )
    assert whole(got[0][0]) > 0
    assert got[0][0] == got[0][1]
    assert got[0][2] == got[0][3]


@pytest.mark.parametrize("kind", SIDES)
def test_buckets_follow_days_past_due(built: dict[str, Path], kind: str) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), "
        f"sum(CASE WHEN aging_bucket <> CASE "
        f"WHEN due_date IS NULL THEN 'NO_DUE_DATE' "
        f"WHEN due_date >= month_end THEN 'CURRENT' "
        f"WHEN due_date >= month_end - 30 THEN 'DAYS_1_30' "
        f"WHEN due_date >= month_end - 60 THEN 'DAYS_31_60' "
        f"WHEN due_date >= month_end - 90 THEN 'DAYS_61_90' "
        f"ELSE 'OVER_90' END THEN 1 ELSE 0 END) FROM fct_{kind}_open_item",
    )
    assert whole(got[0][0]) > 0
    assert got[0][1] == 0


@pytest.mark.parametrize("kind", SIDES)
def test_report_has_every_bucket_at_every_month_end(
    built: dict[str, Path], kind: str
) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), count(DISTINCT aging_bucket), "
        f"(SELECT count(*) FROM dim_date WHERE is_month_end) "
        f"FROM rpt_{kind}_aging",
    )
    assert got[0][1] == len(BUCKETS)
    assert got[0][0] == len(BUCKETS) * whole(got[0][2])
    assert whole(got[0][2]) > 0
    names = rows(built["db"], f"SELECT DISTINCT aging_bucket FROM rpt_{kind}_aging")
    assert {name for (name,) in names} == BUCKETS


@pytest.mark.parametrize("kind", SIDES)
def test_report_counts_match_the_fact(built: dict[str, Path], kind: str) -> None:
    got = rows(
        built["db"],
        f"SELECT (SELECT sum(invoice_count) FROM rpt_{kind}_aging), "
        f"(SELECT count(*) FROM fct_{kind}_open_item)",
    )
    assert got[0][0] == got[0][1]
    assert whole(got[0][1]) > 0


@pytest.mark.parametrize("kind", SIDES)
def test_null_due_date_warns_and_reaches_the_no_due_date_bucket(
    built: dict[str, Path], fresh: Path, tmp_path: Path, kind: str
) -> None:
    first = rows(
        built["db"],
        f"SELECT invoice_id, count(*) FROM fct_{kind}_open_item "
        f"GROUP BY invoice_id ORDER BY invoice_id LIMIT 1",
    )
    invoice, months = first[0]
    con = duckdb.connect(str(fresh))
    con.execute(
        f"UPDATE raw.{kind}_invoices SET due_date = NULL WHERE invoice_id = ?",
        [invoice],
    )
    con.close()
    results = run_dbt("build", fresh, tmp_path)
    assert results["exit"] == "0"
    assert failed(results) == []
    test = f"not_null_stg_{kind}_invoices_due_date"
    assert results[test] == "warn"
    summary = rows(
        fresh, "SELECT test_count FROM dq_test_summary WHERE result = 'warn'"
    )
    assert whole(summary[0][0]) == 1
    stored = rows(fresh, f"SELECT count(*) FROM dq_failures.{test}")
    assert whole(stored[0][0]) == 1
    got = rows(
        fresh,
        f"SELECT invoice_id, aging_bucket, days_past_due "
        f"FROM fct_{kind}_open_item WHERE due_date IS NULL",
    )
    assert got == [(invoice, "NO_DUE_DATE", None)] * whole(months)
    report = rows(
        fresh,
        f"SELECT sum(invoice_count) FROM rpt_{kind}_aging "
        f"WHERE aging_bucket = 'NO_DUE_DATE'",
    )
    assert whole(report[0][0]) == whole(months)


@pytest.mark.parametrize(("kind", "table", "column"), SETTLEMENTS)
def test_planted_missing_settlement_fails_only_the_control_tie(
    fresh: Path, tmp_path: Path, kind: str, table: str, column: str
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(
        f"DELETE FROM raw.{table} WHERE {column} = "
        f"(SELECT min({column}) FROM raw.{table})"
    )
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert failed(results) == [f"assert_{kind}_open_items_tie_to_control_account"]


@pytest.mark.parametrize("kind", SIDES)
def test_planted_bigger_invoice_fails_the_control_tie_but_not_the_report_tie(
    fresh: Path, tmp_path: Path, kind: str
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(
        f"UPDATE raw.{kind}_invoices SET amount_cents = amount_cents + 100 "
        f"WHERE invoice_id = (SELECT min(invoice_id) FROM raw.{kind}_invoices)"
    )
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert failed(results) == [f"assert_{kind}_open_items_tie_to_control_account"]


@pytest.mark.parametrize("kind", SIDES)
def test_fact_off_by_one_cent_fails_both_ties(
    built: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    results = broken_run(
        built,
        tmp_path,
        f"fct_{kind}_open_item",
        "    open_cents,\n",
        "    open_cents + 1 as open_cents,\n",
    )
    assert failed(results) == sorted(
        [
            f"assert_{kind}_open_items_tie_to_control_account",
            f"assert_{kind}_aging_ties_to_open_items",
        ]
    )


@pytest.mark.parametrize("kind", SIDES)
def test_report_with_zero_amounts_fails_only_the_report_tie(
    built: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    results = broken_run(
        built,
        tmp_path,
        f"rpt_{kind}_aging",
        "cast(coalesce(totals.open_cents, 0) as bigint) as open_cents",
        "cast(0 as bigint) as open_cents",
    )
    assert failed(results) == [f"assert_{kind}_aging_ties_to_open_items"]


@pytest.mark.parametrize("edge", [0, 30, 60, 90])
def test_bucket_edge_change_breaks_the_unit_tests(
    built: dict[str, Path], tmp_path: Path, edge: int
) -> None:
    project = copy_project(tmp_path / "project")
    for kind in SIDES:
        model = project / "models" / "marts" / f"fct_{kind}_open_item.sql"
        text = model.read_text(encoding="utf-8")
        old = f"month_end - due_date <= {edge} then"
        assert text.count(old) == 1
        model.write_text(
            text.replace(old, f"month_end - due_date < {edge} then"), "utf-8"
        )
    results = run_dbt("test --select test_type:unit", built["db"], tmp_path, project)
    assert results["exit"] != "0"
    assert failed(results) == [
        "unit:ap_aging_bucket_edges",
        "unit:ar_aging_bucket_edges",
    ]
