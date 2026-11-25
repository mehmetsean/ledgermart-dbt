import json
from pathlib import Path
from typing import Any

import duckdb

SEED = 1
MONTHS = 2
SIZE = "small"
MARTS = [
    "dim_account",
    "dim_customer",
    "dim_date",
    "dim_vendor",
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
NOTE = "Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan."
TRIAL = (
    "select period, sum(debit_cents), sum(credit_cents) "
    "from fct_trial_balance_monthly group by period order by period"
)
INCOME = (
    "select statements.period, sum(case when accounts.account_type = 'REVENUE' "
    "then statements.amount_cents else -statements.amount_cents end) "
    "from rpt_income_statement_monthly as statements "
    "inner join dim_account as accounts "
    "on statements.account_id = accounts.account_id "
    "group by statements.period order by statements.period"
)
CASH = (
    "select strftime(month_end, '%Y-%m-%d'), gl_cash_cents "
    "from fct_cash_bridge_monthly order by month_end"
)


def collect(db: Path) -> dict[str, Any]:
    con = duckdb.connect(str(db), read_only=True)
    try:
        trial = con.execute(TRIAL).fetchall()
        income = con.execute(INCOME).fetchall()
        cash = con.execute(CASH).fetchall()
        counts = {}
        for mart in MARTS:
            row = con.execute(f"select count(*) from {mart}").fetchone()
            assert row is not None
            counts[mart] = int(row[0])
    finally:
        con.close()
    return {
        "note": NOTE,
        "seed": SEED,
        "months": MONTHS,
        "size": SIZE,
        "trial_balance_cents": {
            str(p): {"debit": int(d), "credit": int(c)} for p, d, c in trial
        },
        "net_income_cents": {str(p): int(n) for p, n in income},
        "ending_cash_cents": {str(m): int(c) for m, c in cash},
        "row_counts": counts,
    }


def dump(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def differences(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    found = []
    for key in sorted(set(expected) | set(actual)):
        if expected.get(key) != actual.get(key):
            found.append(f"{key}: golden {expected.get(key)} built {actual.get(key)}")
    return found
