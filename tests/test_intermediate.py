import json
import shutil
from pathlib import Path
from typing import Any

import duckdb
import pytest

from .dbt_helpers import (
    ROOT,
    copy_project,
    data_test_names,
    failed,
    read_manifest,
    run_dbt,
    unit_test_names,
)

MODELS = [
    "int_ap_open_items",
    "int_ar_open_items",
    "int_cash_bank_bridge",
    "int_entry_totals",
    "int_journal_lines_enriched",
    "int_month_ends",
]
DIMENSION_TESTS = [
    "relationships_int_cash_bank_bridge_month_end__date_day__ref_dim_date_",
    "relationships_int_journal_lines_enriched_account_id__account_id__ref_dim_account_",
    "relationships_int_journal_lines_enriched_period_end__date_day__ref_dim_date_",
    "relationships_int_journal_lines_enriched_posting_date__date_day__ref_dim_date_",
    "relationships_int_month_ends_month_end__date_day__ref_dim_date_",
]
UNIT_TESTS = [
    "ap_early_payment_counts_once_the_invoice_exists",
    "ap_open_items_follow_payments_to_date",
    "ap_overpayment_shows_negative_open_amount",
    "ar_early_receipt_counts_once_the_invoice_exists",
    "ar_open_items_follow_receipts_to_date",
    "ar_overpayment_shows_negative_open_amount",
    "cash_bridge_ties_bank_plus_reconciling_items",
    "close_window_line_keeps_previous_period",
    "credit_normal_account_signs",
    "entry_totals_with_zero_lines_and_an_unbalanced_entry",
    "month_ends_cover_every_month_including_leap_february",
    "unknown_account_line_is_kept_without_sign",
    "zero_amount_line_is_kept_with_zero_sign",
]
GL_BY_ROLE = (
    "SELECT e.month_end, coalesce(sum(CASE WHEN a.normal_balance = 'DEBIT' "
    "THEN l.debit_cents - l.credit_cents ELSE l.credit_cents - l.debit_cents END), 0) "
    "FROM int_month_ends e "
    "LEFT JOIN raw.journal_lines l ON l.posting_date <= e.month_end "
    "AND l.account_id IN (SELECT account_id FROM raw.chart_of_accounts "
    "WHERE role = '{role}') "
    "LEFT JOIN raw.chart_of_accounts a ON a.account_id = l.account_id "
    "GROUP BY e.month_end ORDER BY e.month_end"
)


def rows(db: Path, sql: str) -> list[tuple[Any, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    out = con.execute(sql).fetchall()
    con.close()
    return out


def test_clean_build_runs_models_and_unit_tests(built: dict[str, Path]) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert failed(results) == []
    for model in MODELS:
        assert results[model] == "success"
    manifest = read_manifest(built["work"])
    units = unit_test_names(manifest, "intermediate")
    assert units == UNIT_TESTS
    assert all(results[f"unit:{name}"] == "pass" for name in UNIT_TESTS)
    tests = data_test_names(manifest, "intermediate")
    assert set(DIMENSION_TESTS) <= set(tests)
    assert "unique_int_month_ends_month_end" in tests
    assert all(results[name] == "pass" for name in tests)


def test_intermediate_models_are_tables(built: dict[str, Path]) -> None:
    kinds = rows(
        built["db"],
        "SELECT table_name, table_type FROM information_schema.tables "
        "WHERE table_name LIKE 'int_%' ORDER BY table_name",
    )
    assert kinds == [(name, "BASE TABLE") for name in MODELS]


def test_enriched_lines_keep_every_line_and_cents(built: dict[str, Path]) -> None:
    sql = "SELECT count(*), sum(debit_cents), sum(credit_cents) FROM {}"
    raw = rows(built["db"], sql.format("raw.journal_lines"))
    got = rows(built["db"], sql.format("int_journal_lines_enriched"))
    assert raw == got
    assert got[0][1] == got[0][2]


def test_signed_amount_matches_normal_balance(built: dict[str, Path]) -> None:
    bad = rows(
        built["db"],
        "SELECT count(*) FROM int_journal_lines_enriched WHERE signed_amount_cents "
        "<> CASE WHEN normal_balance = 'CREDIT' THEN -net_debit_cents "
        "ELSE net_debit_cents END",
    )
    credit = rows(
        built["db"],
        "SELECT count(*) FROM int_journal_lines_enriched "
        "WHERE normal_balance = 'CREDIT' AND signed_amount_cents > 0",
    )
    assert bad == [(0,)]
    assert credit[0][0] > 0


def test_entry_totals_balance_on_clean_data(built: dict[str, Path]) -> None:
    got = rows(
        built["db"],
        "SELECT count(*), sum(abs(difference_cents)), sum(line_count) "
        "FROM int_entry_totals",
    )
    entries = rows(built["db"], "SELECT count(DISTINCT je_id) FROM raw.journal_lines")
    lines = rows(built["db"], "SELECT count(*) FROM raw.journal_lines")
    assert got[0][1] == 0
    assert got[0][0] == entries[0][0]
    assert got[0][2] == lines[0][0]


def test_month_ends_follow_posting_dates(built: dict[str, Path]) -> None:
    got = rows(built["db"], "SELECT month_end FROM int_month_ends ORDER BY 1")
    dates = rows(
        built["db"],
        "SELECT min(posting_date), max(posting_date) FROM raw.journal_lines",
    )
    assert len(got) == 2
    assert str(got[0][0]) == "2025-01-31"
    assert str(got[1][0]) == "2025-02-28"
    assert str(dates[0][0]) == "2025-01-01"


def test_open_items_tie_to_control_accounts(built: dict[str, Path]) -> None:
    for kind, role in (("ar", "AR_CONTROL"), ("ap", "AP_CONTROL")):
        gl = rows(built["db"], GL_BY_ROLE.format(role=role))
        sub = rows(
            built["db"],
            "SELECT e.month_end, coalesce(sum(o.open_cents), 0) FROM int_month_ends e "
            f"LEFT JOIN int_{kind}_open_items o ON o.month_end = e.month_end "
            "GROUP BY e.month_end ORDER BY e.month_end",
        )
        assert gl == sub
        assert any(total != 0 for _, total in sub)


def test_open_items_have_no_zero_rows(
    built: dict[str, Path],
) -> None:
    zero = rows(
        built["db"],
        "SELECT (SELECT count(*) FROM int_ar_open_items WHERE open_cents = 0) "
        "+ (SELECT count(*) FROM int_ap_open_items WHERE open_cents = 0)",
    )
    assert zero == [(0,)]


def test_cash_bridge_ties_on_clean_data(built: dict[str, Path]) -> None:
    got = rows(
        built["db"],
        "SELECT month_end, difference_cents, reconciling_item_count "
        "FROM int_cash_bank_bridge ORDER BY month_end",
    )
    assert [d for _, d, _ in got] == [0, 0]
    assert [c for _, _, c in got] == [3, 1]
    gl = rows(built["db"], GL_BY_ROLE.format(role="CASH"))
    bridge = rows(
        built["db"],
        "SELECT month_end, gl_cash_cents FROM int_cash_bank_bridge ORDER BY 1",
    )
    assert gl == bridge


def edit_and_build(fresh: Path, tmp_path: Path, sql: str) -> dict[str, str]:
    con = duckdb.connect(str(fresh))
    con.execute(sql)
    con.close()
    return run_dbt("build", fresh, tmp_path)


def test_dropped_receipt_leaves_ar_above_control(fresh: Path, tmp_path: Path) -> None:
    amount = rows(
        fresh,
        "SELECT amount_cents FROM raw.ar_receipts WHERE receipt_id = 'ARR-000003'",
    )
    results = edit_and_build(
        fresh, tmp_path, "DELETE FROM raw.ar_receipts WHERE receipt_id = 'ARR-000003'"
    )
    assert failed(results) == ["assert_ar_open_items_tie_to_control_account"]
    gl = rows(fresh, GL_BY_ROLE.format(role="AR_CONTROL"))
    sub = rows(
        fresh,
        "SELECT month_end, sum(open_cents) FROM int_ar_open_items "
        "GROUP BY month_end ORDER BY month_end",
    )
    control = {str(month): total for month, total in gl}
    diff = {str(month): total - control[str(month)] for month, total in sub}
    assert diff == {"2025-01-31": 0, "2025-02-28": amount[0][0]}


def test_shifted_bank_amount_breaks_the_bridge(fresh: Path, tmp_path: Path) -> None:
    results = edit_and_build(
        fresh,
        tmp_path,
        "UPDATE raw.bank_transactions SET amount_cents = amount_cents + 5 "
        "WHERE bank_txn_id = 'BK-000001'",
    )
    assert failed(results) == ["assert_gl_cash_ties_to_bank_plus_reconciling_items"]
    got = rows(
        fresh,
        "SELECT difference_cents FROM int_cash_bank_bridge ORDER BY month_end",
    )
    assert got == [(-5,), (-5,)]


def test_unbalanced_entry_shows_in_entry_totals(fresh: Path, tmp_path: Path) -> None:
    results = edit_and_build(
        fresh,
        tmp_path,
        "UPDATE raw.journal_lines SET debit_cents = debit_cents + 7 "
        "WHERE line_id = 'JL-0000139'",
    )
    assert failed(results) == ["assert_every_entry_balances"]
    got = rows(
        fresh,
        "SELECT je_id, difference_cents FROM int_entry_totals "
        "WHERE difference_cents <> 0",
    )
    assert got == [("JE-000070", 7)]


def test_unit_test_fails_when_the_sign_logic_is_broken(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    model = project / "models" / "intermediate" / "int_journal_lines_enriched.sql"
    text = model.read_text(encoding="utf-8")
    assert "when 'CREDIT' then lines.credit_cents - lines.debit_cents" in text
    model.write_text(
        text.replace(
            "when 'CREDIT' then lines.credit_cents - lines.debit_cents",
            "when 'CREDIT' then lines.debit_cents - lines.credit_cents",
        ),
        encoding="utf-8",
    )
    db = tmp_path / "broken.duckdb"
    shutil.copyfile(built["db"], db)
    results = run_dbt("test --select test_type:unit", db, tmp_path, project)
    assert results["exit"] != "0"
    assert failed(results) == ["unit:credit_normal_account_signs"]


@pytest.mark.parametrize("name", MODELS)
def test_models_do_not_read_raw_directly(name: str) -> None:
    text = (ROOT / "models" / "intermediate" / f"{name}.sql").read_text("utf-8")
    assert "source(" not in text
