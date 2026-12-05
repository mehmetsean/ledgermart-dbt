import json
import re
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ledgermart_dbt.loader import load_raw

from .dbt_helpers import (
    MONEY,
    ROOT,
    TABLES,
    data_test_names,
    failed,
    model_names,
    read_manifest,
    run_dbt,
    versioned_name,
)


def test_clean_build_passes(built: dict[str, Path]) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert results["exit"] == "0", results["out"]
    assert failed(results) == []
    manifest = read_manifest(built["work"])
    models = model_names(manifest, "staging")
    assert models == sorted(f"stg_{table}" for table in TABLES)
    tests = data_test_names(manifest, "staging")
    assert len(tests) > len(models)
    for name in models + tests:
        assert results[name] in ("success", "pass")
    assert "unique_stg_journal_lines_line_id" in tests
    assert "unique_stg_chart_of_accounts_account_id" in tests


def test_row_counts_and_cents_match_raw(built: dict[str, Path]) -> None:
    con = duckdb.connect(str(built["db"]), read_only=True)
    for table in TABLES:
        raw = con.execute(f"SELECT count(*) FROM raw.{table}").fetchone()
        stg = con.execute(f"SELECT count(*) FROM stg_{table}").fetchone()
        assert raw == stg
    for table, expr in MONEY.items():
        raw = con.execute(f"SELECT sum({expr}) FROM raw.{table}").fetchone()
        stg = con.execute(f"SELECT sum({expr}) FROM stg_{table}").fetchone()
        assert raw == stg
        assert raw is not None and raw[0] != 0
    kind = con.execute(
        "SELECT data_type FROM information_schema.columns "
        "WHERE table_name = 'stg_journal_lines' AND column_name = 'debit_cents'"
    ).fetchone()
    assert kind == ("BIGINT",)
    con.close()


def test_every_model_and_column_has_a_description(built: dict[str, Path]) -> None:
    manifest = read_manifest(built["work"])
    models = {
        versioned_name(node["unique_id"]): node
        for node in manifest["nodes"].values()
        if node["resource_type"] == "model"
    }
    staging = {k: v for k, v in models.items() if k.startswith("stg_")}
    assert len(staging) == len(TABLES)
    assert sorted(models) == sorted(
        model_names(manifest, "staging")
        + model_names(manifest, "intermediate")
        + model_names(manifest, "marts")
        + model_names(manifest, "dq")
    )
    con = duckdb.connect(str(built["db"]), read_only=True)
    for node in models.values():
        assert node["description"].strip()
        actual = con.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = ? ORDER BY ordinal_position",
            [node["alias"]],
        ).fetchall()
        assert sorted(column for (column,) in actual) == sorted(node["columns"])
        for column in node["columns"].values():
            assert column["description"].strip()
    con.close()


def test_every_source_table_has_freshness_config(built: dict[str, Path]) -> None:
    manifest = read_manifest(built["work"])
    every = list(manifest["sources"].values())
    names = ["dq_failures"] + ["raw"] * len(TABLES)
    assert sorted(s["source_name"] for s in every) == names
    sources = [s for s in every if s["source_name"] == "raw"]
    assert sorted(s["name"] for s in sources) == sorted(TABLES)
    for item in sources:
        assert item["loaded_at_field"] == "_loaded_at"
        assert item["freshness"]["warn_after"]["period"] == "day"
        assert item["freshness"]["error_after"]["count"] == 7


def test_staging_models_have_no_joins() -> None:
    for path in (ROOT / "models" / "staging").glob("*.sql"):
        assert not re.search(r"\bjoin\b", path.read_text(encoding="utf-8"), re.I)


def test_trim_and_empty_to_null(fresh: Path, tmp_path: Path) -> None:
    run_dbt("run", fresh, tmp_path)
    con = duckdb.connect(str(fresh))
    con.execute("UPDATE raw.vendors SET vendor_name = '  Padded Co  '")
    con.execute("UPDATE raw.journal_lines SET memo = '   '")
    names = con.execute("SELECT DISTINCT vendor_name FROM stg_vendors").fetchall()
    memos = con.execute("SELECT DISTINCT memo FROM stg_journal_lines").fetchall()
    con.close()
    assert names == [("Padded Co",)]
    assert memos == [(None,)]


def test_roles_are_codes_or_null(built: dict[str, Path]) -> None:
    con = duckdb.connect(str(built["db"]), read_only=True)
    roles = con.execute("SELECT DISTINCT role FROM stg_chart_of_accounts").fetchall()
    raw = con.execute(
        "SELECT count(*) FROM raw.chart_of_accounts WHERE role IS NULL"
    ).fetchone()
    nulls = con.execute(
        "SELECT count(*) FROM stg_chart_of_accounts WHERE role IS NULL"
    ).fetchone()
    con.close()
    codes = {"CASH", "AP_CONTROL", "AR_CONTROL"}
    assert {role for (role,) in roles} == codes | {None}
    assert nulls is not None and nulls[0] > 0
    assert raw == nulls


AP_FACT_VENDOR = "relationships_fct_ap_open_item_vendor_id__vendor_id__ref_dim_vendor_"
AR_FACT_CUSTOMER = (
    "relationships_fct_ar_open_item_customer_id__customer_id__ref_dim_customer_"
)
BREAKS = [
    (
        "INSERT INTO raw.chart_of_accounts SELECT * FROM raw.chart_of_accounts "
        "WHERE account_id = (SELECT min(account_id) FROM raw.chart_of_accounts)",
        "unique_stg_chart_of_accounts_account_id",
        None,
    ),
    (
        "UPDATE raw.journal_lines SET account_id = '9999' WHERE line_id = "
        "(SELECT min(line_id) FROM raw.journal_lines)",
        "relationships_stg_journal_lines_account_id__account_id__ref_stg_chart_of_accounts_",
        None,
    ),
    (
        "UPDATE raw.ap_invoices SET vendor_id = 'V-9999' WHERE invoice_id = "
        "(SELECT min(invoice_id) FROM raw.ap_invoices)",
        "relationships_stg_ap_invoices_vendor_id__vendor_id__ref_stg_vendors_",
        AP_FACT_VENDOR,
    ),
    (
        "UPDATE raw.ar_invoices SET customer_id = 'C-9999' WHERE invoice_id = "
        "(SELECT min(invoice_id) FROM raw.ar_invoices)",
        "relationships_stg_ar_invoices_customer_id__customer_id__ref_stg_customers_",
        AR_FACT_CUSTOMER,
    ),
    (
        "UPDATE raw.chart_of_accounts SET account_type = 'BOGUS' "
        "WHERE account_id = (SELECT min(account_id) FROM raw.chart_of_accounts)",
        "accepted_values_stg_chart_of_accounts_account_type__ASSET__LIABILITY__EQUITY__REVENUE__EXPENSE",
        None,
    ),
    (
        "UPDATE raw.customers SET customer_name = NULL WHERE customer_id = "
        "(SELECT min(customer_id) FROM raw.customers)",
        "not_null_stg_customers_customer_name",
        None,
    ),
    (
        "INSERT INTO raw.reconciling_items SELECT * FROM raw.reconciling_items "
        "WHERE ref_id = (SELECT min(ref_id) FROM raw.reconciling_items)",
        "unique_combination_stg_reconciling_items_month_end__ref_id",
        None,
    ),
]


@pytest.mark.parametrize(("sql", "expected", "extra"), BREAKS)
def test_planted_break_fails_the_matching_test(
    fresh: Path, tmp_path: Path, sql: str, expected: str, extra: str | None
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(sql)
    con.close()
    results = run_dbt("build", fresh, tmp_path)
    assert results["exit"] != "0"
    want = {expected} if extra is None else {expected, extra}
    assert set(failed(results)) == want


def test_freshness_passes_for_new_load_and_errors_for_old(
    source: Path, tmp_path: Path
) -> None:
    db = tmp_path / "fresh.duckdb"
    load_raw(source, db)
    assert run_dbt("source freshness", db, tmp_path)["exit"] == "0"
    old = datetime.now(UTC) - timedelta(days=30)
    load_raw(source, db, loaded_at=old)
    assert run_dbt("source freshness", db, tmp_path)["exit"] != "0"


@pytest.fixture(scope="module")
def editable(built: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("editable") / "edit.duckdb"
    shutil.copyfile(built["db"], db)
    return db


@settings(max_examples=60, deadline=None)
@given(
    text=st.text(alphabet="abcXYZ 019-", max_size=12),
    pad=st.text(alphabet=" ", max_size=4),
)
def test_trim_property(editable: Path, text: str, pad: str) -> None:
    value = pad + text + pad
    con = duckdb.connect(str(editable))
    con.execute("UPDATE raw.vendors SET vendor_name = ?", [value])
    got = con.execute("SELECT DISTINCT vendor_name FROM stg_vendors").fetchall()
    con.close()
    assert got == [(value.strip(" ") or None,)]
