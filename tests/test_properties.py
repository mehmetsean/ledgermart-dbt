import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from ledgermart_dbt.loader import load_raw

from .dbt_helpers import failed, run_dbt
from .test_trial_balance import SINGULAR

EXAMPLES = 6
AR_LEDGER = (
    "select ends.month_end, "
    "coalesce(sum(lines.debit_cents - lines.credit_cents), 0) "
    "from (select distinct last_day(posting_date) as month_end "
    "from raw.journal_lines) as ends "
    "left join (select lines.* from raw.journal_lines as lines "
    "inner join raw.chart_of_accounts as accounts "
    "on lines.account_id = accounts.account_id and accounts.role = '{role}') "
    "as lines on lines.posting_date <= ends.month_end "
    "group by ends.month_end order by ends.month_end"
)
OPEN_ITEMS = (
    "select month_end, sum(open_cents) from {mart} group by month_end "
    "order by month_end"
)


def rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    out = con.execute(sql).fetchall()
    con.close()
    return out


def make_world(folder: Path, seed: int, months: int) -> tuple[Path, dict[str, str]]:
    source = folder / "source"
    command = [sys.executable, "-P", "-m", "synthbiz", "generate", "--seed", str(seed)]
    command += ["--months", str(months), "--size", "small", "--out", str(source)]
    subprocess.run(command, check=True, capture_output=True)
    db = folder / "world.duckdb"
    load_raw(source, db)
    return db, run_dbt("build", db, folder)


def open_items_match_ledger(db: Path, kind: str, role: str) -> int:
    ledger = rows(db, AR_LEDGER.format(role=role))
    items = {
        month_end: cents
        for month_end, cents in rows(
            db, OPEN_ITEMS.format(mart=f"fct_{kind}_open_item")
        )
    }
    for month_end, cents in ledger:
        expected = cents if kind == "ar" else -int(str(cents))
        assert items.get(month_end, 0) == expected
    return len(ledger)


@settings(
    max_examples=EXAMPLES,
    deadline=None,
    derandomize=True,
    database=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(seed=st.integers(min_value=1, max_value=40), months=st.integers(1, 3))
def test_invariants_hold_for_random_seeds_and_month_counts(
    seed: int, months: int, tmp_path_factory: pytest.TempPathFactory
) -> None:
    folder = tmp_path_factory.mktemp(f"world{seed}x{months}")
    db, results = make_world(folder, seed, months)
    check_invariants(db, results, months)


def test_invariants_hold_across_a_year_end(tmp_path: Path) -> None:
    db, results = make_world(tmp_path, 1, 14)
    periods = check_invariants(db, results, 14)
    assert len(periods) == 14
    assert periods[11:] == ["2025-12", "2026-01", "2026-02"]


def check_invariants(db: Path, results: dict[str, str], months: int) -> list[str]:
    assert results["exit"] == "0", results["out"]
    assert failed(results) == []
    assert all(results[name] == "pass" for name in SINGULAR)

    trial = rows(
        db,
        "select period, sum(debit_cents), sum(credit_cents) "
        "from fct_trial_balance_monthly group by period order by period",
    )
    assert len(trial) >= months
    assert all(debit == credit for _, debit, credit in trial)
    periods = [str(period) for period, _, _ in trial]

    sheet = rows(
        db,
        "select period, "
        "sum(case when report_section = 'ASSETS' then amount_cents else 0 end), "
        "sum(case when report_section <> 'ASSETS' then amount_cents else 0 end) "
        "from rpt_balance_sheet_monthly group by period",
    )
    assert len(sheet) == len(trial)
    assert all(assets == claims for _, assets, claims in sheet)

    total = rows(
        db,
        "select (select sum(debit_cents) from fct_gl_line), "
        "(select sum(debit_cents) from raw.journal_lines), "
        "(select sum(credit_cents) from fct_gl_line), "
        "(select sum(credit_cents) from raw.journal_lines), "
        "(select count(*) from fct_gl_line), "
        "(select count(*) from raw.journal_lines)",
    )[0]
    assert total[0] == total[1]
    assert total[2] == total[3]
    assert total[4] == total[5]
    assert int(str(total[4])) > 0

    assert open_items_match_ledger(db, "ar", "AR_CONTROL") >= months
    assert open_items_match_ledger(db, "ap", "AP_CONTROL") >= months
    return periods


def test_open_item_check_fails_when_an_open_item_is_deleted(
    built: dict[str, Path], tmp_path: Path
) -> None:
    db = tmp_path / "broken.duckdb"
    shutil.copyfile(built["db"], db)
    assert open_items_match_ledger(db, "ar", "AR_CONTROL") == 2
    con = duckdb.connect(str(db))
    con.execute("delete from fct_ar_open_item where open_cents > 0")
    con.close()
    with pytest.raises(AssertionError):
        open_items_match_ledger(db, "ar", "AR_CONTROL")
