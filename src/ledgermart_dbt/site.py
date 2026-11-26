import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from pathlib import Path

import duckdb

from ledgermart_dbt.loader import names_link

NOTE = "Synthetic data from synthbiz. All rights reserved by Mehmet Tuzunkan."
DISCLAIMER = (
    "Decision support only. Not legal, tax, accounting or assurance advice. "
    "No guarantee of compliance."
)
LICENSE = (
    "All rights reserved. You may view the code and run it to evaluate it. "
    "Commercial use needs a paid license from Mehmet Tuzunkan: "
    "https://www.linkedin.com/in/mstuzunkan"
)
PAGES = [
    ("index.html", "Home"),
    ("walkthrough.html", "Walkthrough"),
    ("limits.html", "Limits"),
    ("dbt-docs/index.html", "dbt docs"),
]

Rows = list[tuple[object, ...]]


class SiteError(Exception):
    pass


@dataclass
class SiteData:
    line_count: int
    entry_count: int
    account_count: int
    first_period: str
    last_period: str
    last_month_end: str
    trial: Rows
    income: Rows
    sheet: Rows
    ar_aging: Rows
    ap_aging: Rows
    cash: Rows
    metrics: list[tuple[str, int]]
    tests: Rows


def one(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[object, ...]:
    row = con.execute(sql).fetchone()
    if row is None:
        raise SiteError(f"query returned no row: {sql}")
    return row


def as_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SiteError(f"expected a whole number, got {value!r}")
    return value


def collect(db: Path) -> SiteData:
    con = duckdb.connect(str(db), read_only=True)
    try:
        lines = one(
            con,
            "select count(*), count(distinct je_id), min(period), max(period) "
            "from raw.journal_lines",
        )
        accounts = one(con, "select count(*) from dim_account")
        month_end = one(
            con,
            "select strftime(max(month_end), '%Y-%m-%d') from fct_cash_bridge_monthly",
        )
        trial = con.execute(
            "select period, sum(debit_cents), sum(credit_cents) "
            "from fct_trial_balance_monthly group by period order by period"
        ).fetchall()
        income = con.execute(
            "select period, "
            "sum(case when report_section = 'REVENUE' then amount_cents else 0 end), "
            "sum(case when report_section = 'EXPENSES' then amount_cents else 0 end) "
            "from rpt_income_statement_monthly group by period order by period"
        ).fetchall()
        sheet = con.execute(
            "select report_section, sum(amount_cents) from rpt_balance_sheet_monthly "
            "where period = (select max(period) from rpt_balance_sheet_monthly) "
            "group by report_section order by report_section"
        ).fetchall()
        aging = "select aging_bucket, invoice_count, open_cents from {} "
        aging += "where month_end = (select max(month_end) from {}) "
        aging += "order by bucket_order"
        ar_aging = con.execute(aging.format("rpt_ar_aging", "rpt_ar_aging")).fetchall()
        ap_aging = con.execute(aging.format("rpt_ap_aging", "rpt_ap_aging")).fetchall()
        cash = con.execute(
            "select strftime(month_end, '%Y-%m-%d'), gl_cash_cents, "
            "bank_balance_cents, reconciling_cents, difference_cents, ties_to_bank "
            "from fct_cash_bridge_monthly order by month_end"
        ).fetchall()
        if not cash:
            raise SiteError("fct_cash_bridge_monthly has no rows")
        tests = con.execute(
            "select result, test_count from dq_test_summary order by result"
        ).fetchall()
        revenue = sum(as_int(row[1]) for row in income)
        expense = sum(as_int(row[2]) for row in income)
        metrics = [
            ("revenue", revenue),
            ("operating_expense", expense),
            ("net_income", revenue - expense),
            ("open_ar", sum(as_int(row[2]) for row in ar_aging)),
            ("open_ap", sum(as_int(row[2]) for row in ap_aging)),
            ("ending_cash", as_int(cash[-1][1])),
            ("total_debits", sum(as_int(row[1]) for row in trial)),
            ("total_credits", sum(as_int(row[2]) for row in trial)),
        ]
    finally:
        con.close()
    if as_int(lines[0]) == 0:
        raise SiteError("raw.journal_lines has no rows")
    return SiteData(
        line_count=as_int(lines[0]),
        entry_count=as_int(lines[1]),
        account_count=as_int(accounts[0]),
        first_period=str(lines[2]),
        last_period=str(lines[3]),
        last_month_end=str(month_end[0]),
        trial=trial,
        income=income,
        sheet=sheet,
        ar_aging=ar_aging,
        ap_aging=ap_aging,
        cash=cash,
        metrics=metrics,
        tests=tests,
    )


def money(cents: object) -> str:
    value = as_int(cents)
    sign = "-" if value < 0 else ""
    whole, part = divmod(abs(value), 100)
    return f"{sign}{whole:,}.{part:02d}"


def count(value: object) -> str:
    return f"{as_int(value):,}"


def table(caption: str, heads: list[str], rows: list[list[str]]) -> str:
    head = "".join(f'<th scope="col">{escape(h)}</th>' for h in heads)
    body = ""
    for row in rows:
        cells = "".join(f"<td>{escape(c)}</td>" for c in row)
        body += f"<tr>{cells}</tr>"
    return (
        f'<div class="scroll" role="region" aria-label="{escape(caption)}" '
        'tabindex="0"><table>'
        f"<caption>{escape(caption)}</caption>"
        f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"
    )


def page(name: str, title: str, body: str) -> str:
    links = ""
    for target, label in PAGES:
        current = ' aria-current="page"' if target == name else ""
        links += f'<li><a href="{target}"{current}>{label}</a></li>'
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{escape(title)} | ledgermart-dbt</title>\n"
        '<link rel="stylesheet" href="style.css">\n</head>\n<body>\n'
        '<a class="skip" href="#main">Skip to content</a>\n'
        f'<header><p class="brand">ledgermart-dbt</p><nav aria-label="Main">'
        f"<ul>{links}</ul></nav></header>\n"
        f'<main id="main">\n{body}\n</main>\n'
        f"<footer><p>{escape(NOTE)}</p><p>{escape(DISCLAIMER)}</p>"
        f"<p>{escape(LICENSE)}</p></footer>\n</body>\n</html>\n"
    )


def landing(data: SiteData) -> str:
    ties = sum(1 for row in data.cash if row[5] is True)
    passed = sum(as_int(row[1]) for row in data.tests if row[0] == "pass")
    body = (
        "<h1>A ledger as a finance star schema in dbt</h1>\n"
        '<p class="lead">ledgermart-dbt turns synthetic bookkeeping tables into '
        "a trial balance, two statements, AR and AP aging, a cash bridge and "
        "eight metrics on DuckDB. Tests encode accounting rules.</p>\n"
        f'<p class="note">{escape(NOTE)}</p>\n'
        "<h2>Numbers from this build</h2>\n"
        '<ul class="facts">'
        f"<li><strong>{count(data.line_count)}</strong> journal lines in "
        f"<strong>{count(data.entry_count)}</strong> entries, "
        f"{escape(data.first_period)} to {escape(data.last_period)}</li>"
        f"<li><strong>{count(passed)}</strong> dbt tests passed</li>"
        f"<li><strong>{ties} of {len(data.cash)}</strong> month ends where GL "
        "cash ties to the bank plus reconciling items</li></ul>\n"
        "<h2>Read next</h2>\n"
        '<ul class="cards">'
        '<li><a href="walkthrough.html">Walkthrough</a>: from the raw ledger to '
        "the metrics, with the numbers of this build.</li>"
        '<li><a href="dbt-docs/index.html">dbt docs</a>: every model and column, '
        "with the lineage graph.</li>"
        '<li><a href="limits.html">Limits</a>: what this project does not '
        "claim.</li></ul>"
    )
    return page("index.html", "Home", body)


def walkthrough(data: SiteData) -> str:
    unit = "Amounts are cents divided by 100."
    trial = table(
        "Trial balance totals by period",
        ["Period", "Debits", "Credits", "Difference"],
        [
            [str(r[0]), money(r[1]), money(r[2]), money(as_int(r[1]) - as_int(r[2]))]
            for r in data.trial
        ],
    )
    income = table(
        "Income statement by period",
        ["Period", "Revenue", "Expenses", "Net income"],
        [
            [str(r[0]), money(r[1]), money(r[2]), money(as_int(r[1]) - as_int(r[2]))]
            for r in data.income
        ],
    )
    sheet = table(
        f"Balance sheet at {data.last_period}",
        ["Section", "Amount"],
        [[str(r[0]).title(), money(r[1])] for r in data.sheet],
    )
    sections = {str(r[0]): as_int(r[1]) for r in data.sheet}
    missing = [n for n in ("ASSETS", "LIABILITIES", "EQUITY") if n not in sections]
    if missing:
        gap_line = (
            f"Assets minus liabilities minus equity: n/a (no {', '.join(missing)} row)."
        )
    else:
        gap = sections["ASSETS"] - sections["LIABILITIES"] - sections["EQUITY"]
        gap_line = f"Assets minus liabilities minus equity: {money(gap)}."
    heads = ["Bucket", "Invoices", "Open amount"]

    def aging(caption: str, rows: Rows) -> str:
        cells = [[str(r[0]), count(r[1]), money(r[2])] for r in rows]
        return table(caption, heads, cells)

    cash = table(
        "Cash bridge by month end",
        ["Month end", "GL cash", "Bank", "Reconciling", "Difference", "Ties"],
        [
            [
                str(r[0]),
                money(r[1]),
                money(r[2]),
                money(r[3]),
                money(r[4]),
                "yes" if r[5] is True else "no",
            ]
            for r in data.cash
        ],
    )
    metrics = table(
        "Metrics over the whole window",
        ["Metric", "Value"],
        [[name, money(value)] for name, value in data.metrics],
    )
    results = table(
        "Test summary",
        ["Result", "Count"],
        [[str(r[0]), count(r[1])] for r in data.tests],
    )
    body = (
        "<h1>Walkthrough</h1>\n"
        f'<p class="note">{escape(NOTE)} {escape(unit)} Every number on this '
        "page is read from the built DuckDB file.</p>\n"
        "<h2>1. The raw ledger</h2>\n"
        f"<p>The loader checks the source files and writes "
        f"{count(data.line_count)} journal lines in {count(data.entry_count)} "
        f"entries over {count(data.account_count)} accounts, from "
        f"{escape(data.first_period)} to {escape(data.last_period)}. "
        "Money stays in integer cents.</p>\n"
        "<h2>2. Trial balance</h2>\n"
        "<p>Totals by period. The model has one row for every account and "
        "month. Debits equal credits in every period.</p>\n" + trial + "\n"
        "<h2>3. Statements</h2>\n"
        "<p>The income statement is built on the trial balance. The balance "
        "sheet has a net income to date row in equity, because there is no "
        "year end close.</p>\n" + income + "\n" + sheet + "\n"
        f"<p>{escape(gap_line)}</p>\n"
        "<h2>4. Aging</h2>\n"
        f"<p>Open invoices by bucket at {escape(data.last_month_end)}. Credit "
        "balances reduce their bucket.</p>\n"
        + aging("AR aging", data.ar_aging)
        + "\n"
        + aging("AP aging", data.ap_aging)
        + "\n"
        "<h2>5. Cash bridge</h2>\n"
        "<p>GL cash against the bank balance plus the reconciling items at each "
        "month end.</p>\n" + cash + "\n"
        "<h2>6. Metrics</h2>\n"
        "<p>The eight metrics of the semantic layer. Flows add up over the "
        "window and balances take the last month end. These values come from "
        "plain SQL on the reports, the same comparison the tests use.</p>\n"
        + metrics
        + "\n"
        "<h2>7. Tests</h2>\n"
        "<p>The result of every dbt test in the build, from the view "
        "dq_test_summary.</p>\n" + results
    )
    return page("walkthrough.html", "Walkthrough", body)


def limits(data: SiteData) -> str:
    body = (
        "<h1>Limits</h1>\n"
        f'<p class="note">{escape(NOTE)}</p>\n'
        "<ul>"
        f"<li>One fictional company and {count(data.line_count)} journal lines. "
        "The models fit the synthetic tables only.</li>"
        "<li>Only DuckDB is tested. Cloud warehouses are not run.</li>"
        "<li>The models are a teaching and reference design. They are not a "
        "certified chart of accounts, GAAP or IFRS guidance, or a close or "
        "compliance tool.</li>"
        "<li>There is no year end close. The balance sheet carries a net income "
        "to date row.</li>"
        "<li>The layered build is slower than a plain query for each report at "
        "every size tried. See the benchmark file in the repo.</li>"
        "<li>The dbt docs page is generated by dbt. It is not covered by the "
        "browser check, which covers the three pages written here.</li>"
        "<li>This site is built on your machine by scripts/build_site.py, "
        "after dbt deps has installed the dbt package. There is no hosted "
        "copy.</li></ul>\n"
        f"<p>{escape(DISCLAIMER)} Output is called an analysis.</p>"
    )
    return page("limits.html", "Limits", body)


def check_target(path: Path) -> None:
    if path.is_symlink():
        raise SiteError(f"refusing a linked path: {path}")
    if path.exists() and not path.is_file():
        raise SiteError(f"not a regular file: {path}")


def save(path: Path, write: Callable[[Path], object]) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.unlink(missing_ok=True)
    try:
        write(tmp)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def text_writer(text: str) -> Callable[[Path], object]:
    return lambda tmp: tmp.write_text(text, encoding="utf-8")


def write_site(db: Path, out: Path, docs_html: Path) -> list[Path]:
    data = collect(db)
    if not docs_html.is_file():
        raise SiteError(f"dbt docs file not found: {docs_html}")
    if names_link(out):
        raise SiteError(f"refusing a linked folder: {out}")
    out = out.resolve()
    docs = out / "dbt-docs"
    for folder in (out, docs):
        if folder.is_symlink():
            raise SiteError(f"refusing a linked folder: {folder}")
        if folder.exists() and not folder.is_dir():
            raise SiteError(f"not a folder: {folder}")
    texts = {
        out / "index.html": landing(data),
        out / "walkthrough.html": walkthrough(data),
        out / "limits.html": limits(data),
    }
    css = Path(__file__).with_name("site.css")
    targets = [docs / "index.html", out / "style.css", *texts]
    for path in targets:
        check_target(path)
    docs.mkdir(parents=True, exist_ok=True)
    save(docs / "index.html", lambda tmp: shutil.copyfile(docs_html, tmp))
    save(out / "style.css", lambda tmp: shutil.copyfile(css, tmp))
    for path, text in texts.items():
        save(path, text_writer(text))
    return [*texts, out / "style.css", docs / "index.html"]
