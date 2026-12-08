import json
import re
import shutil
import statistics
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

ROOT = Path(__file__).resolve().parent.parent.parent
DBT = Path(sys.executable).parent / "dbt"
TRIAL = "fct_trial_balance_monthly"
INCOME = "rpt_income_statement_monthly"
SHEET = "rpt_balance_sheet_monthly"
ORDER = " order by account_id, period"

TRIAL_CTES = """
with bounds as (
    select
        min(least(
            cast(posting_date as date), cast(period || '-01' as date)
        )) as first_day,
        max(greatest(
            cast(posting_date as date), cast(period || '-01' as date)
        )) as last_day
    from raw.journal_lines
),
periods as (
    select
        strftime(month_start, '%Y-%m') as period,
        cast(last_day(cast(month_start as date)) as date) as period_end
    from bounds,
        unnest(generate_series(
            date_trunc('month', first_day),
            date_trunc('month', last_day),
            interval 1 month
        )) as t (month_start)
),
moves as (
    select
        accounts.account_id,
        periods.period,
        periods.period_end,
        accounts.account_type,
        coalesce(sum(lines.debit_cents), 0) as debit_cents,
        coalesce(sum(lines.credit_cents), 0) as credit_cents
    from raw.chart_of_accounts as accounts
    cross join periods
    left join raw.journal_lines as lines
        on accounts.account_id = lines.account_id and periods.period = lines.period
    group by
        accounts.account_id,
        periods.period,
        periods.period_end,
        accounts.account_type
),
trial as (
    select
        *,
        sum(debit_cents - credit_cents) over (
            partition by account_id order by period
        ) as closing_cents
    from moves
)
"""
NAIVE_TRIAL = (
    TRIAL_CTES
    + """
select
    account_id,
    period,
    period_end,
    cast(closing_cents - debit_cents + credit_cents as bigint),
    cast(debit_cents as bigint),
    cast(credit_cents as bigint),
    cast(closing_cents as bigint)
from trial
"""
    + ORDER
)
NAIVE_INCOME = (
    TRIAL_CTES
    + """
select
    account_id,
    period,
    period_end,
    case account_type when 'REVENUE' then 'REVENUE' else 'EXPENSES' end,
    cast(
        case account_type
            when 'REVENUE' then credit_cents - debit_cents
            else debit_cents - credit_cents
        end as bigint
    )
from trial
where account_type in ('REVENUE', 'EXPENSE')
"""
    + ORDER
)
NAIVE_SHEET = (
    TRIAL_CTES
    + """
select * from (
    select
        account_id,
        period,
        period_end,
        case account_type
            when 'ASSET' then 'ASSETS' when 'LIABILITY' then 'LIABILITIES' else 'EQUITY'
        end as report_section,
        cast(
            case account_type when 'ASSET' then closing_cents else -closing_cents end
            as bigint
        ) as amount_cents
    from trial
    where account_type in ('ASSET', 'LIABILITY', 'EQUITY')
    union all
    select
        'NET_INCOME_TO_DATE',
        period,
        period_end,
        'EQUITY',
        cast(-sum(closing_cents) as bigint)
    from trial
    where account_type in ('REVENUE', 'EXPENSE')
    group by period, period_end
)
"""
    + ORDER
)


@dataclass(frozen=True)
class Report:
    name: str
    model: str
    layered: str
    naive: str


REPORTS = [
    Report("trial balance", TRIAL, f"select * from {TRIAL}" + ORDER, NAIVE_TRIAL),
    Report("income statement", INCOME, f"select * from {INCOME}" + ORDER, NAIVE_INCOME),
    Report("balance sheet", SHEET, f"select * from {SHEET}" + ORDER, NAIVE_SHEET),
]


class BenchmarkMismatch(Exception):
    pass


@dataclass(frozen=True)
class Result:
    report: str
    rows: int
    build_s: float
    models_s: float
    read_s: float
    naive_s: float


def check_equal(
    name: str, layered: list[tuple[Any, ...]], naive: list[tuple[Any, ...]]
) -> None:
    if len(layered) != len(naive):
        raise BenchmarkMismatch(f"{name}: {len(layered)} rows vs {len(naive)} rows")
    for number, (left, right) in enumerate(zip(layered, naive, strict=True)):
        if left != right:
            raise BenchmarkMismatch(f"{name}: row {number} differs: {left} vs {right}")


def fetch(db: Path, sql: str) -> list[tuple[Any, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def verify(db: Path) -> dict[str, int]:
    counts = {}
    for report in REPORTS:
        layered = fetch(db, report.layered)
        check_equal(report.name, layered, fetch(db, report.naive))
        counts[report.name] = len(layered)
    return counts


RUNS_MAX = 100


def median_seconds(
    action: Callable[[], object],
    runs: int,
    clock: Callable[[], float] = time.perf_counter,
) -> float:
    if type(runs) is not int or not 1 <= runs <= RUNS_MAX:
        raise ValueError(f"runs must be a whole number from 1 to {RUNS_MAX}")
    times = []
    for _ in range(runs):
        start = clock()
        action()
        times.append(clock() - start)
    return statistics.median(times)


def dbt_run(db: Path, work: Path, model: str) -> float:
    env = {
        "PATH": str(DBT.parent),
        "LEDGERMART_DB": str(db),
        "DBT_PROJECT_DIR": str(ROOT),
        "DBT_PROFILES_DIR": str(ROOT / "profiles" / "duckdb"),
        "DBT_TARGET_PATH": str(work / "target"),
        "DBT_LOG_PATH": str(work / "logs"),
        "DBT_PARTIAL_PARSE": "false",
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    }
    command = [str(DBT), "run", "--select", f"+{model}"]
    subprocess.run(command, env=env, check=True, capture_output=True)
    path = work / "target" / "run_results.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return float(data["elapsed_time"])


def measure_report(raw: Path, work: Path, report: Report, runs: int) -> Result:
    work.mkdir(parents=True, exist_ok=True)
    db = work / "built.duckdb"
    inner: list[float] = []

    def build() -> None:
        shutil.copyfile(raw, db)
        inner.append(dbt_run(db, work, report.model))

    build_s = median_seconds(build, runs)
    models_s = statistics.median(inner)
    layered = fetch(db, report.layered)
    check_equal(report.name, layered, fetch(db, report.naive))
    read_s = median_seconds(lambda: fetch(db, report.layered), runs)
    naive_s = median_seconds(lambda: fetch(raw, report.naive), runs)
    return Result(report.name, len(layered), build_s, models_s, read_s, naive_s)


def measure(raw: Path, work: Path, runs: int) -> list[Result]:
    raw, work = raw.resolve(), work.resolve()
    return [measure_report(raw, work / f"r{n}", r, runs) for n, r in enumerate(REPORTS)]


def table(label: str, journal_lines: int, results: list[Result]) -> str:
    head = f"### {label}, {journal_lines} journal lines\n\n"
    head += "| Report | Rows | dbt run (s) | Models only (s) "
    head += "| Read built (s) | Naive (s) |\n"
    head += "| --- | ---: | ---: | ---: | ---: | ---: |\n"
    lines = [
        f"| {r.report} | {r.rows} | {r.build_s:.3f} | {r.models_s:.3f} "
        f"| {r.read_s:.4f} | {r.naive_s:.4f} |"
        for r in results
    ]
    return head + "\n".join(lines) + "\n"


@dataclass(frozen=True)
class Case:
    journal_lines: int
    results: tuple[Result, ...]


HEAD = re.compile(r"^### .*, (\d+) journal lines$", re.M)
ROW = re.compile(
    r"^\| ([a-z ]+) \| (\d+) \| ([\d.]+) \| ([\d.]+) \| ([\d.]+) \| ([\d.]+) \|$"
)


def parse_cases(text: str) -> list[Case]:
    cases = []
    parts = HEAD.split(text)
    for lines, body in zip(parts[1::2], parts[2::2], strict=True):
        found = [ROW.match(x) for x in body.split("\n")]
        rows = [m for m in found if m is not None]
        results = tuple(
            Result(m[1], int(m[2]), *(float(m[n]) for n in range(3, 7))) for m in rows
        )
        cases.append(Case(int(lines), results))
    return cases


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def ms(seconds: float) -> str:
    return f"{seconds * 1000:.1f}"


def reading(cases: list[Case], runs: int) -> str:
    rows = [r for c in cases for r in c.results]
    if not rows:
        raise ValueError("no benchmark rows")
    build = [r.build_s for r in rows]
    read = [r.read_s for r in rows]
    naive = [r.naive_s for r in rows]
    gap = max(abs(r.read_s - r.naive_s) for r in rows)
    lines = [c.journal_lines for c in cases]
    slower = sum(r.build_s > r.naive_s for r in rows)
    if slower == len(rows):
        where = "in every row"
    else:
        where = f"in {slower} of {len(rows)} rows"
    sizes = plural(len(cases), "size")
    text = "\n## Reading\n\n"
    text += f"- A fresh layered build is slower than the naive query {where}. "
    text += "The build pays for dbt start up and for writing tables. "
    text += "The naive query only reads.\n"
    text += f"- Reading a built table took between {ms(min(read))} and "
    text += f"{ms(max(read))} ms and the naive query between {ms(min(naive))} and "
    text += f"{ms(max(naive))} ms. The largest gap between the two in one row is "
    text += f"about {ms(gap)} ms in the tables above. Which one is faster can "
    text += "change between runs, and no significance test was run.\n"
    text += f"- Across {min(lines)} to {max(lines)} journal lines the dbt run took "
    text += f"between {min(build):.1f} and {max(build):.1f} s, "
    text += f"and {sizes} on one machine show no growth trend in these runs "
    text += f"and no growth rate is fitted. At the {sizes} "
    text += f"tested, the naive query stayed at or below {ms(max(naive))} ms.\n"
    text += "- The layers are not a speed claim. They are for shared logic that "
    text += "is written once, tested once and reused by every report "
    text += "(see ADR 0004 and ADR 0015).\n"
    text += f"- One machine, one seed, {plural(runs, 'run')}. "
    text += "Numbers from another machine can differ.\n"
    text += "- The script does not record other work running on the machine. "
    text += f"The tables show medians of {plural(runs, 'run')} with no spread, "
    text += "so the noise between runs is not in the file.\n"
    text += "- The commit that was measured is not recorded in this file.\n"
    status = "measured" if slower == len(rows) else "not true in every row"
    text += "\n## Complexity claims\n\n"
    text += "| Claim | Status |\n| --- | --- |\n"
    text += "| Staging is a scan, O(N) | not measured |\n"
    text += "| Entry totals are one hash aggregate, O(N) | not measured |\n"
    text += "| Trial balance is O(A P log P) for A accounts and P periods "
    text += "| not measured |\n"
    text += "| Layered and naive reports return equal rows "
    text += "| measured, every row above |\n"
    text += "| A fresh layered build is slower than the naive query at these sizes "
    text += f"| {status} |\n"
    return text
