import json
from pathlib import Path
from typing import Any

import duckdb
import pytest

from .dbt_helpers import (
    ROOT,
    copy_project,
    data_test_names,
    failed,
    model_names,
    model_node,
    read_manifest,
    run_dbt,
    unit_test_names,
)

DIMENSIONS = [
    "dim_account",
    "dim_customer_v1",
    "dim_customer_v2",
    "dim_date",
    "dim_vendor",
]
FACTS = [
    "fct_ap_open_item",
    "fct_ar_open_item",
    "fct_cash_bridge_monthly",
    "fct_gl_line",
    "fct_trial_balance_monthly",
    "rpt_ap_aging",
    "rpt_ar_aging",
    "rpt_balance_sheet_monthly",
    "rpt_income_statement_monthly",
]
UNIT_TESTS = [
    "ap_aging_bucket_edges",
    "ap_aging_report_on_an_empty_fact_has_zero_rows_for_every_bucket",
    "ap_aging_report_sums_each_bucket",
    "ar_aging_bucket_edges",
    "ar_aging_report_on_an_empty_fact_has_zero_rows_for_every_bucket",
    "ar_aging_report_sums_each_bucket",
    "balance_sheet_adds_cumulative_net_income_to_equity",
    "cash_bridge_fact_flags_a_negative_one_cent_break",
    "cash_bridge_fact_flags_a_tie_and_a_one_cent_break",
    "date_spine_covers_leap_february_and_flags_the_29th",
    "date_spine_covers_the_period_label_of_a_close_window_line",
    "date_spine_labels_the_last_quarter_and_year_end",
    "date_spine_moves_to_the_next_quarter_after_31_march",
    "gl_line_full_refresh_keeps_every_period",
    "gl_line_incremental_lookback_crosses_the_year_end",
    "gl_line_incremental_on_an_empty_table_loads_every_line",
    "gl_line_incremental_reloads_latest_period_and_one_before",
    "income_statement_signs_revenue_and_expense",
    "trial_balance_carries_the_balance_through_a_quiet_period",
    "trial_balance_rolls_opening_to_closing_for_two_accounts",
    "trial_balance_uses_the_period_label_across_the_year_end",
]
MONTH_END_UNIT_TESTS = [n for n in UNIT_TESTS if n.startswith("date_spine")][:3]
MART_TESTS = [
    "accepted_values_dim_account_account_type__ASSET__LIABILITY__EQUITY__REVENUE__EXPENSE",
    "accepted_values_dim_account_normal_balance__DEBIT__CREDIT",
    "accepted_values_dim_account_report_section__ASSETS__LIABILITIES__EQUITY__REVENUE__EXPENSES",
    "accepted_values_dim_account_role__CASH__AP_CONTROL__AR_CONTROL",
    "accepted_values_dim_account_statement__BALANCE_SHEET__INCOME_STATEMENT",
    "accepted_values_dim_date_quarter_number__False__1__2__3__4",
    "accepted_values_fct_ap_open_item_aging_bucket__CURRENT__DAYS_1_30__DAYS_31_60__DAYS_61_90__OVER_90__NO_DUE_DATE",
    "accepted_values_fct_ar_open_item_aging_bucket__CURRENT__DAYS_1_30__DAYS_31_60__DAYS_61_90__OVER_90__NO_DUE_DATE",
    "accepted_values_rpt_ap_aging_aging_bucket__CURRENT__DAYS_1_30__DAYS_31_60__DAYS_61_90__OVER_90__NO_DUE_DATE",
    "accepted_values_rpt_ar_aging_aging_bucket__CURRENT__DAYS_1_30__DAYS_31_60__DAYS_61_90__OVER_90__NO_DUE_DATE",
    "accepted_values_rpt_balance_sheet_monthly_report_section__ASSETS__LIABILITIES__EQUITY",
    "accepted_values_rpt_income_statement_monthly_report_section__REVENUE__EXPENSES",
    "not_null_dim_account_account_id",
    "not_null_dim_account_account_name",
    "not_null_dim_account_account_type",
    "not_null_dim_account_normal_balance",
    "not_null_dim_account_report_section",
    "not_null_dim_account_statement",
    "not_null_dim_customer_v1_customer_id",
    "not_null_dim_customer_v1_customer_name",
    "not_null_dim_customer_v1_terms_days",
    "not_null_dim_customer_v2_customer_id",
    "not_null_dim_customer_v2_customer_name",
    "not_null_dim_customer_v2_payment_terms_days",
    "not_null_dim_date_date_day",
    "not_null_dim_date_is_month_end",
    "not_null_dim_date_month_end",
    "not_null_dim_date_month_start",
    "not_null_dim_date_period",
    "not_null_dim_date_quarter_label",
    "not_null_dim_date_quarter_number",
    "not_null_dim_date_year_number",
    "not_null_dim_vendor_category",
    "not_null_dim_vendor_terms_days",
    "not_null_dim_vendor_vendor_id",
    "not_null_dim_vendor_vendor_name",
    "not_null_fct_ap_open_item_aging_bucket",
    "not_null_fct_ap_open_item_invoice_cents",
    "not_null_fct_ap_open_item_invoice_date",
    "not_null_fct_ap_open_item_invoice_id",
    "not_null_fct_ap_open_item_month_end",
    "not_null_fct_ap_open_item_open_cents",
    "not_null_fct_ap_open_item_payment_cents",
    "not_null_fct_ar_open_item_aging_bucket",
    "not_null_fct_ar_open_item_invoice_cents",
    "not_null_fct_ar_open_item_invoice_date",
    "not_null_fct_ar_open_item_invoice_id",
    "not_null_fct_ar_open_item_month_end",
    "not_null_fct_ar_open_item_open_cents",
    "not_null_fct_ar_open_item_receipt_cents",
    "not_null_fct_cash_bridge_monthly_bank_balance_cents",
    "not_null_fct_cash_bridge_monthly_difference_cents",
    "not_null_fct_cash_bridge_monthly_gl_cash_cents",
    "not_null_fct_cash_bridge_monthly_month_end",
    "not_null_fct_cash_bridge_monthly_reconciling_cents",
    "not_null_fct_cash_bridge_monthly_reconciling_item_count",
    "not_null_fct_cash_bridge_monthly_ties_to_bank",
    "not_null_fct_gl_line_account_id",
    "not_null_fct_gl_line_credit_cents",
    "not_null_fct_gl_line_debit_cents",
    "not_null_fct_gl_line_je_id",
    "not_null_fct_gl_line_line_id",
    "not_null_fct_gl_line_net_debit_cents",
    "not_null_fct_gl_line_period",
    "not_null_fct_gl_line_period_end",
    "not_null_fct_gl_line_posting_date",
    "not_null_fct_gl_line_signed_amount_cents",
    "not_null_fct_trial_balance_monthly_account_id",
    "not_null_fct_trial_balance_monthly_closing_net_debit_cents",
    "not_null_fct_trial_balance_monthly_credit_cents",
    "not_null_fct_trial_balance_monthly_debit_cents",
    "not_null_fct_trial_balance_monthly_opening_net_debit_cents",
    "not_null_fct_trial_balance_monthly_period",
    "not_null_fct_trial_balance_monthly_period_end",
    "not_null_rpt_ap_aging_aging_bucket",
    "not_null_rpt_ap_aging_bucket_order",
    "not_null_rpt_ap_aging_invoice_count",
    "not_null_rpt_ap_aging_month_end",
    "not_null_rpt_ap_aging_open_cents",
    "not_null_rpt_ar_aging_aging_bucket",
    "not_null_rpt_ar_aging_bucket_order",
    "not_null_rpt_ar_aging_invoice_count",
    "not_null_rpt_ar_aging_month_end",
    "not_null_rpt_ar_aging_open_cents",
    "not_null_rpt_balance_sheet_monthly_account_id",
    "not_null_rpt_balance_sheet_monthly_amount_cents",
    "not_null_rpt_balance_sheet_monthly_period",
    "not_null_rpt_balance_sheet_monthly_period_end",
    "not_null_rpt_balance_sheet_monthly_report_section",
    "not_null_rpt_income_statement_monthly_account_id",
    "not_null_rpt_income_statement_monthly_amount_cents",
    "not_null_rpt_income_statement_monthly_period",
    "not_null_rpt_income_statement_monthly_period_end",
    "not_null_rpt_income_statement_monthly_report_section",
    "relationships_fct_ap_open_item_month_end__month_end__ref_dim_date_",
    "relationships_fct_ap_open_item_vendor_id__vendor_id__ref_dim_vendor_",
    "relationships_fct_ar_open_item_customer_id__customer_id__ref_dim_customer_",
    "relationships_fct_ar_open_item_month_end__month_end__ref_dim_date_",
    "relationships_fct_cash_bridge_monthly_month_end__month_end__ref_dim_date_",
    "relationships_fct_gl_line_account_id__account_id__ref_dim_account_",
    "relationships_fct_gl_line_posting_date__date_day__ref_dim_date_",
    "relationships_fct_trial_balance_monthly_account_id__account_id__ref_dim_account_",
    "relationships_fct_trial_balance_monthly_period_end__month_end__ref_dim_date_",
    "relationships_rpt_ap_aging_month_end__month_end__ref_dim_date_",
    "relationships_rpt_ar_aging_month_end__month_end__ref_dim_date_",
    "relationships_rpt_income_statement_monthly_account_id__account_id__ref_dim_account_",
    "unique_combination_fct_ap_open_item_month_end__invoice_id",
    "unique_combination_fct_ar_open_item_month_end__invoice_id",
    "unique_combination_fct_trial_balance_monthly_account_id__period",
    "unique_combination_rpt_ap_aging_month_end__aging_bucket",
    "unique_combination_rpt_ar_aging_month_end__aging_bucket",
    "unique_combination_rpt_balance_sheet_monthly_account_id__period",
    "unique_combination_rpt_income_statement_monthly_account_id__period",
    "unique_dim_account_account_id",
    "unique_dim_customer_v1_customer_id",
    "unique_dim_customer_v2_customer_id",
    "unique_dim_date_date_day",
    "unique_dim_vendor_vendor_id",
    "unique_fct_cash_bridge_monthly_month_end",
    "unique_fct_gl_line_line_id",
]
SOURCE_DATES = [
    ("stg_journal_lines", "posting_date"),
    ("int_journal_lines_enriched", "period_end"),
    ("stg_ar_invoices", "invoice_date"),
    ("stg_ar_receipts", "receipt_date"),
    ("stg_ap_invoices", "invoice_date"),
    ("stg_ap_payments", "payment_date"),
    ("stg_reconciling_items", "month_end"),
]


def rows(db: Path, sql: str) -> list[tuple[Any, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    out = con.execute(sql).fetchall()
    con.close()
    return out


def test_clean_build_runs_every_mart_and_its_tests(built: dict[str, Path]) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert failed(results) == []
    manifest = read_manifest(built["work"])
    assert model_names(manifest, "marts") == DIMENSIONS + FACTS
    assert all(results[name] == "success" for name in DIMENSIONS + FACTS)
    assert unit_test_names(manifest, "marts") == UNIT_TESTS
    assert all(results[f"unit:{name}"] == "pass" for name in UNIT_TESTS)
    tests = data_test_names(manifest, "marts")
    assert tests == MART_TESTS
    assert all(results[name] == "pass" for name in tests)


def test_every_mart_has_an_enforced_contract_and_typed_columns(
    built: dict[str, Path],
) -> None:
    manifest = read_manifest(built["work"])
    for name in DIMENSIONS + FACTS:
        node = model_node(manifest, name)
        assert node["config"]["contract"]["enforced"] is True
        want = "incremental" if name == "fct_gl_line" else "table"
        assert node["config"]["materialized"] == want
        assert node["columns"]
        for column in node["columns"].values():
            assert column["data_type"]


def test_dimension_keys_have_unique_and_not_null_tests(built: dict[str, Path]) -> None:
    manifest = read_manifest(built["work"])
    names = data_test_names(manifest, "marts")
    for table, key in (
        ("dim_account", "account_id"),
        ("dim_customer_v1", "customer_id"),
        ("dim_customer_v2", "customer_id"),
        ("dim_date", "date_day"),
        ("dim_vendor", "vendor_id"),
    ):
        assert f"unique_{table}_{key}" in names
        assert f"not_null_{table}_{key}" in names


def test_party_and_account_dimensions_match_staging(built: dict[str, Path]) -> None:
    for dim, stg in (
        ("dim_account", "stg_chart_of_accounts"),
        ("dim_customer", "stg_customers"),
        ("dim_customer_v1", "stg_customers"),
        ("dim_vendor", "stg_vendors"),
    ):
        got = rows(built["db"], f"SELECT count(*) FROM {dim}")
        want = rows(built["db"], f"SELECT count(*) FROM {stg}")
        assert want[0][0] > 0
        assert got == want


def test_account_sections_follow_account_type(built: dict[str, Path]) -> None:
    got = rows(
        built["db"],
        "SELECT account_type, statement, report_section, count(*) "
        "FROM dim_account GROUP BY ALL ORDER BY 1",
    )
    sections = {(t, s, r) for t, s, r, _ in got}
    assert sections == {
        ("ASSET", "BALANCE_SHEET", "ASSETS"),
        ("EQUITY", "BALANCE_SHEET", "EQUITY"),
        ("EXPENSE", "INCOME_STATEMENT", "EXPENSES"),
        ("LIABILITY", "BALANCE_SHEET", "LIABILITIES"),
        ("REVENUE", "INCOME_STATEMENT", "REVENUE"),
    }


def test_date_spine_is_whole_months_without_gaps(built: dict[str, Path]) -> None:
    got = rows(
        built["db"],
        "SELECT min(date_day), max(date_day), count(*), "
        "count(*) FILTER (WHERE is_month_end), count(DISTINCT period) FROM dim_date",
    )[0]
    assert str(got[0]) == "2025-01-01"
    assert str(got[1]) == "2025-02-28"
    assert got[2] == 31 + 28
    assert got[3] == 2
    assert got[4] == 2
    bad = rows(
        built["db"],
        "SELECT count(*) FROM dim_date WHERE period <> strftime(date_day, '%Y-%m') "
        "OR month_end <> last_day(date_day) OR is_month_end <> (date_day = month_end) "
        "OR month_start <> date_trunc('month', date_day) "
        "OR quarter_label <> year_number || '-Q' || quarter_number",
    )
    assert bad == [(0,)]


def test_date_spine_matches_month_ends_and_covers_every_source_date(
    built: dict[str, Path],
) -> None:
    month_ends = rows(built["db"], "SELECT month_end FROM int_month_ends ORDER BY 1")
    spine = rows(
        built["db"], "SELECT date_day FROM dim_date WHERE is_month_end ORDER BY 1"
    )
    assert month_ends == spine
    for table, column in SOURCE_DATES:
        orphans = rows(
            built["db"],
            f"SELECT count(*) FROM {table} WHERE {column} IS NOT NULL "
            f"AND {column} NOT IN (SELECT date_day FROM dim_date)",
        )
        total = rows(built["db"], f"SELECT count(*) FROM {table}")
        assert total[0][0] > 0
        assert orphans == [(0,)], (table, column)


BREAKS = [
    (
        "INSERT INTO raw.chart_of_accounts SELECT * FROM raw.chart_of_accounts "
        "WHERE account_id = (SELECT min(account_id) FROM raw.chart_of_accounts)",
        "dim_account",
        ("unique_dim_account_account_id",),
    ),
    (
        "INSERT INTO raw.customers SELECT * FROM raw.customers "
        "WHERE customer_id = (SELECT min(customer_id) FROM raw.customers)",
        "dim_customer",
        (
            "unique_dim_customer_v1_customer_id",
            "unique_dim_customer_v2_customer_id",
        ),
    ),
    (
        "UPDATE raw.vendors SET vendor_name = NULL WHERE vendor_id = "
        "(SELECT min(vendor_id) FROM raw.vendors)",
        "dim_vendor",
        ("not_null_dim_vendor_vendor_name",),
    ),
    (
        "UPDATE raw.chart_of_accounts SET account_type = 'BOGUS' "
        "WHERE account_id = (SELECT min(account_id) FROM raw.chart_of_accounts)",
        "dim_account",
        ("accepted_values_dim_account_account_type",),
    ),
    (
        "UPDATE raw.journal_lines SET account_id = '9999' WHERE line_id = "
        "(SELECT min(line_id) FROM raw.journal_lines)",
        "int_journal_lines_enriched",
        ("relationships_int_journal_lines_enriched_account_id",),
    ),
]


@pytest.mark.parametrize(("sql", "model", "expected"), BREAKS)
def test_planted_break_fails_the_matching_mart_test(
    fresh: Path, tmp_path: Path, sql: str, model: str, expected: tuple[str, ...]
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(sql)
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    results = run_dbt(f"test --select {model}", fresh, tmp_path)
    assert results["exit"] != "0"
    bad = failed(results)
    assert bad
    for name in expected:
        assert any(item.startswith(name) for item in bad), (name, bad)


def test_posting_date_outside_the_spine_fails_the_date_relationship(
    fresh: Path, tmp_path: Path
) -> None:
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    day = rows(fresh, "SELECT min(posting_date) FROM int_journal_lines_enriched")[0][0]
    con = duckdb.connect(str(fresh))
    con.execute("DELETE FROM dim_date WHERE date_day = ?", [day])
    con.close()
    results = run_dbt("test --select int_journal_lines_enriched", fresh, tmp_path)
    assert results["exit"] != "0"
    bad = failed(results)
    expected = "relationships_int_journal_lines_enriched_posting_date"
    assert len(bad) == 1
    assert bad[0].startswith(expected), bad


def test_contract_rejects_a_missing_column(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    model = project / "models" / "marts" / "dim_vendor.sql"
    text = model.read_text(encoding="utf-8")
    assert "    category,\n" in text
    model.write_text(text.replace("    category,\n", ""), encoding="utf-8")
    results = run_dbt("run --select dim_vendor", built["db"], tmp_path, project)
    assert results["exit"] != "0"
    assert results["dim_vendor"] == "error"


def test_unit_test_fails_when_the_month_end_flag_is_broken(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = copy_project(tmp_path / "project")
    model = project / "models" / "marts" / "dim_date.sql"
    text = model.read_text(encoding="utf-8")
    old = "date_day = last_day(date_day) as is_month_end"
    assert old in text
    model.write_text(text.replace(old, "false as is_month_end"), encoding="utf-8")
    results = run_dbt("test --select test_type:unit", built["db"], tmp_path, project)
    assert results["exit"] != "0"
    assert failed(results) == [f"unit:{name}" for name in MONTH_END_UNIT_TESTS]


@pytest.mark.parametrize("name", DIMENSIONS + FACTS)
def test_marts_do_not_read_raw_directly(name: str) -> None:
    text = (ROOT / "models" / "marts" / f"{name}.sql").read_text("utf-8")
    assert "source(" not in text
    assert "raw." not in text


AR_CUSTOMER_TEST = (
    "relationships_fct_ar_open_item_customer_id__customer_id__ref_dim_customer_"
)


def columns_of(db: Path, table: str) -> set[str]:
    sql = (
        "SELECT column_name FROM information_schema.columns "
        f"WHERE table_schema = 'main' AND table_name = '{table}'"
    )
    return {name for (name,) in rows(db, sql)}


def test_customer_versions_differ_only_by_the_renamed_terms_column(
    built: dict[str, Path],
) -> None:
    manifest = read_manifest(built["work"])
    old = set(model_node(manifest, "dim_customer_v1")["columns"])
    new = set(model_node(manifest, "dim_customer_v2")["columns"])
    assert old - new == {"terms_days"}
    assert new - old == {"payment_terms_days"}
    assert columns_of(built["db"], "dim_customer_v1") == old
    assert columns_of(built["db"], "dim_customer") == new
    joined = rows(
        built["db"],
        "SELECT count(*), count(*) FILTER (WHERE v1.terms_days IS DISTINCT FROM "
        "v2.payment_terms_days) FROM dim_customer_v1 AS v1 "
        "FULL JOIN dim_customer AS v2 ON v1.customer_id = v2.customer_id",
    )
    total = rows(built["db"], "SELECT count(*) FROM stg_customers")
    assert total[0][0] > 0
    assert joined == [(total[0][0], 0)]


def test_each_customer_version_builds_its_own_relation(
    built: dict[str, Path],
) -> None:
    manifest = read_manifest(built["work"])
    old = model_node(manifest, "dim_customer_v1")
    new = model_node(manifest, "dim_customer_v2")
    assert (old["version"], old["latest_version"]) == (1, 2)
    assert (new["version"], new["latest_version"]) == (2, 2)
    assert old["relation_name"].endswith('"main"."dim_customer_v1"')
    assert new["relation_name"].endswith('"main"."dim_customer"')
    assert old["deprecation_date"].startswith("2027-06-30")
    assert new["deprecation_date"] is None
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert "has passed its deprecation date" not in " ".join(results["out"].split())
    tables = rows(
        built["db"],
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_name LIKE 'dim_customer%' ORDER BY table_name",
    )
    assert tables == [("dim_customer",), ("dim_customer_v1",)]


def test_a_ref_without_a_version_resolves_to_the_latest(
    built: dict[str, Path], tmp_path: Path
) -> None:
    manifest = read_manifest(built["work"])
    prefix = "test.ledgermart." + AR_CUSTOMER_TEST
    test = next(
        node for key, node in manifest["nodes"].items() if key.startswith(prefix)
    )
    assert test["depends_on"]["nodes"] == [
        "model.ledgermart.dim_customer.v2",
        "model.ledgermart.fct_ar_open_item",
    ]
    for ref, relation in (
        ("ref('dim_customer')", '"main"."dim_customer"'),
        ("ref('dim_customer', v=2)", '"main"."dim_customer"'),
        ("ref('dim_customer', v=1)", '"main"."dim_customer_v1"'),
    ):
        sql = "select * from {{ " + ref + " }}"
        out = run_dbt(["compile", "--inline", sql], built["db"], tmp_path)
        assert out["exit"] == "0", out["out"]
        lines = out["out"].splitlines()
        compiled = lines[lines.index("Compiled inline node is:") + 1]
        assert compiled.startswith("select * from ")
        assert compiled.endswith(relation)


def test_a_past_deprecation_date_only_warns(fresh: Path, tmp_path: Path) -> None:
    project = copy_project(tmp_path / "project")
    yml = project / "models" / "marts" / "_marts.yml"
    text = yml.read_text(encoding="utf-8")
    assert text.count("deprecation_date: 2027-06-30") == 1
    text = text.replace("deprecation_date: 2027-06-30", "deprecation_date: 2020-01-31")
    yml.write_text(text, encoding="utf-8")
    results = run_dbt("run --select +dim_customer", fresh, tmp_path, project)
    assert results["exit"] == "0", results["out"]
    assert results["dim_customer_v1"] == "success"
    assert results["dim_customer_v2"] == "success"
    out = " ".join(results["out"].split())
    assert "Model dim_customer.v1 has passed its deprecation date" in out
