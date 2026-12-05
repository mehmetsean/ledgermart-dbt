import json
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

from ledgermart_dbt.golden import MARTS, collect, differences, dump

from .dbt_helpers import ROOT, whole

SCRIPT = ROOT / "scripts" / "update_golden.py"
GOLDEN = ROOT / "tests" / "golden" / "seed1_months2_small.json"
STALE = "golden file is stale: run python scripts/update_golden.py"


def golden() -> dict[str, object]:
    data: dict[str, object] = json.loads(GOLDEN.read_text(encoding="utf-8"))
    return data


def one(db: Path, sql: str) -> list[tuple[object, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    out = con.execute(sql).fetchall()
    con.close()
    return out


def run_script(*args: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(SCRIPT), *args]
    return subprocess.run(command, capture_output=True, text=True)


def test_marts_match_the_golden_file(built: dict[str, Path]) -> None:
    expected = golden()
    actual = collect(built["db"])
    assert not differences(expected, actual), STALE


def test_golden_file_is_plain_and_marked_synthetic() -> None:
    text = GOLDEN.read_text(encoding="utf-8")
    assert text == dump(golden())
    data = golden()
    assert (data["seed"], data["months"], data["size"]) == (1, 2, "small")
    assert "Synthetic data" in str(data["note"])


def test_golden_numbers_equal_sums_read_from_the_raw_tables(
    built: dict[str, Path],
) -> None:
    db = built["db"]
    data = golden()
    trial = one(
        db,
        "select period, sum(debit_cents), sum(credit_cents) "
        "from raw.journal_lines group by period order by period",
    )
    assert len(trial) == 2
    assert data["trial_balance_cents"] == {
        p: {"debit": d, "credit": c} for p, d, c in trial
    }
    income = one(
        db,
        "select lines.period, sum(lines.credit_cents - lines.debit_cents) "
        "from raw.journal_lines as lines "
        "inner join raw.chart_of_accounts as accounts "
        "on lines.account_id = accounts.account_id "
        "where accounts.account_type in ('REVENUE', 'EXPENSE') "
        "group by lines.period order by lines.period",
    )
    assert len(income) == 2
    assert data["net_income_cents"] == {p: n for p, n in income}
    cash = one(
        db,
        "select strftime(ends.month_end, '%Y-%m-%d'), "
        "sum(lines.debit_cents - lines.credit_cents) "
        "from (select distinct last_day(posting_date) as month_end "
        "from raw.journal_lines) as ends "
        "inner join raw.journal_lines as lines on lines.posting_date <= ends.month_end "
        "inner join raw.chart_of_accounts as accounts "
        "on lines.account_id = accounts.account_id and accounts.role = 'CASH' "
        "group by ends.month_end order by ends.month_end",
    )
    assert len(cash) == 2
    assert data["ending_cash_cents"] == {m: c for m, c in cash}


def test_golden_row_counts_equal_counts_of_the_raw_tables(
    built: dict[str, Path],
) -> None:
    counts = golden()["row_counts"]
    assert isinstance(counts, dict)
    assert sorted(counts) == sorted(MARTS)
    pairs = {
        "fct_gl_line": "journal_lines",
        "dim_account": "chart_of_accounts",
        "dim_customer": "customers",
        "dim_vendor": "vendors",
    }
    for mart, table in pairs.items():
        raw = one(built["db"], f"select count(*) from raw.{table}")[0][0]
        assert counts[mart] > 0
        assert counts[mart] == raw
    assert counts["fct_cash_bridge_monthly"] == 2


def test_differences_names_every_changed_key() -> None:
    base = {"a": 1, "b": {"x": 2}, "c": 3}
    assert differences(base, dict(base)) == []
    other = {"a": 1, "b": {"x": 5}, "d": 4}
    assert differences(base, other) == [
        "b: golden {'x': 2} built {'x': 5}",
        "c: golden 3 built None",
        "d: golden None built 4",
    ]


def test_script_regenerates_the_committed_file(tmp_path: Path) -> None:
    target = tmp_path / "golden.json"
    done = run_script("--golden", str(target))
    assert done.returncode == 0, done.stderr
    assert target.read_text(encoding="utf-8") == GOLDEN.read_text(encoding="utf-8"), (
        STALE
    )
    again = run_script("--check", "--golden", str(target))
    assert again.returncode == 0, again.stderr
    assert again.stderr == ""


def test_script_check_fails_on_a_stale_file(tmp_path: Path) -> None:
    data = golden()
    old = data["row_counts"]
    assert isinstance(old, dict)
    counts = dict(old)
    counts["fct_gl_line"] += 1
    data["row_counts"] = counts
    target = tmp_path / "stale.json"
    target.write_text(dump(data), encoding="utf-8")
    done = run_script("--check", "--golden", str(target))
    assert done.returncode == 1
    lines = done.stderr.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("row_counts: golden {")
    assert lines[1] == STALE


@pytest.mark.parametrize("mart", MARTS)
def test_every_mart_in_the_list_exists(mart: str, built: dict[str, Path]) -> None:
    assert whole(one(built["db"], f"select count(*) from {mart}")[0][0]) > 0
