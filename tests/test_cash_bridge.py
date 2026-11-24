import json
from pathlib import Path

import duckdb
import pytest

from .dbt_helpers import failed, run_dbt
from .test_statements import broken_run
from .test_trial_balance import rows, whole

CASH = "assert_gl_cash_ties_to_bank_plus_reconciling_items"
FACT = "fct_cash_bridge_monthly"
BOTH_PLUS_ONE = (
    "    cast(gl_cash_cents + 1 as bigint) as gl_cash_cents,\n"
    "    cast(bank_balance_cents + 1 as bigint) as bank_balance_cents,\n"
)
BOTH_PLAIN = (
    "    cast(gl_cash_cents as bigint) as gl_cash_cents,\n"
    "    cast(bank_balance_cents as bigint) as bank_balance_cents,\n"
)


def test_cash_bridge_fact_and_test_pass_on_clean_data(built: dict[str, Path]) -> None:
    results = json.loads((built["work"] / "results.json").read_text("utf-8"))
    assert failed(results) == []
    assert results[CASH] == "pass"
    assert results[FACT] == "success"
    assert results["unit:cash_bridge_fact_flags_a_tie_and_a_one_cent_break"] == "pass"
    assert results["unit:cash_bridge_fact_flags_a_negative_one_cent_break"] == "pass"


def test_fact_has_one_row_per_month_end_and_matches_the_intermediate_model(
    built: dict[str, Path],
) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), count(DISTINCT month_end), "
        f"(SELECT count(*) FROM dim_date WHERE is_month_end), "
        f"(SELECT count(*) FROM {FACT} f JOIN int_cash_bank_bridge b "
        f"USING (month_end, gl_cash_cents, bank_balance_cents, "
        f"reconciling_item_count, reconciling_cents, difference_cents)) "
        f"FROM {FACT}",
    )
    assert whole(got[0][0]) > 0
    assert got[0][0] == got[0][1] == got[0][2] == got[0][3]


def test_clean_data_ties_in_every_month(built: dict[str, Path]) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), sum(CASE WHEN ties_to_bank THEN 1 ELSE 0 END), "
        f"sum(abs(difference_cents)), sum(reconciling_item_count) FROM {FACT}",
    )
    assert whole(got[0][0]) > 0
    assert got[0][1] == got[0][0]
    assert got[0][2] == 0
    assert whole(got[0][3]) > 0


def test_gl_cash_equals_the_trial_balance_closing_of_cash_accounts(
    built: dict[str, Path],
) -> None:
    got = rows(
        built["db"],
        f"SELECT count(*), "
        f"sum(CASE WHEN f.gl_cash_cents = t.closing THEN 1 ELSE 0 END) "
        f"FROM {FACT} f JOIN (SELECT b.period_end, sum(b.closing_net_debit_cents) "
        f"AS closing FROM fct_trial_balance_monthly b JOIN dim_account a "
        f"USING (account_id) WHERE a.role = 'CASH' GROUP BY b.period_end) t "
        f"ON f.month_end = t.period_end",
    )
    assert whole(got[0][0]) > 0
    assert got[0][0] == got[0][1]


@pytest.mark.parametrize("shift", [1, -1, 5])
def test_planted_bank_shift_fails_only_the_cash_tie(
    fresh: Path, tmp_path: Path, shift: int
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(
        f"UPDATE raw.bank_transactions SET amount_cents = amount_cents + {shift} "
        f"WHERE bank_txn_id = 'BK-000001'"
    )
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert failed(results) == [CASH]
    got = rows(fresh, f"SELECT difference_cents, ties_to_bank FROM {FACT}")
    assert len(got) > 0
    assert all(diff == -shift and not tie for diff, tie in got)


def test_planted_missing_reconciling_item_fails_only_the_cash_tie(
    fresh: Path, tmp_path: Path
) -> None:
    con = duckdb.connect(str(fresh))
    con.execute(
        "DELETE FROM raw.reconciling_items WHERE ref_id = "
        "(SELECT min(ref_id) FROM raw.reconciling_items)"
    )
    con.close()
    assert run_dbt("run", fresh, tmp_path)["exit"] == "0"
    results = run_dbt("test --select test_type:singular", fresh, tmp_path)
    assert failed(results) == [CASH]
    got = rows(fresh, f"SELECT count(*) FROM {FACT} WHERE NOT ties_to_bank")
    assert whole(got[0][0]) > 0


def test_fact_shifted_on_both_sides_fails_the_trial_balance_tie_only(
    built: dict[str, Path], tmp_path: Path
) -> None:
    results = broken_run(
        built,
        tmp_path,
        FACT,
        BOTH_PLAIN,
        BOTH_PLUS_ONE,
    )
    assert failed(results) == [CASH]


def test_fact_that_always_says_no_fails_the_cash_tie(
    built: dict[str, Path], tmp_path: Path
) -> None:
    results = broken_run(
        built,
        tmp_path,
        FACT,
        "difference_cents = 0 as ties_to_bank",
        "false as ties_to_bank",
    )
    assert failed(results) == [CASH]
