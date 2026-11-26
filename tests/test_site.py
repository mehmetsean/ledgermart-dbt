import http.server
import importlib.util
import json
import os
import re
import shutil
import subprocess
import threading
from html.parser import HTMLParser
from importlib import metadata
from pathlib import Path
from types import ModuleType

import duckdb
import pytest

from ledgermart_dbt.site import PAGES as NAV
from ledgermart_dbt.site import collect, count, money, table, write_site

from .dbt_helpers import ROOT

GOLDEN = ROOT / "tests" / "golden" / "seed1_months2_small.json"
PAGES = ["index.html", "walkthrough.html", "limits.html"]
BAD = (chr(0x2014), chr(0x2013))


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_site_script", ROOT / "scripts" / "build_site.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tiny_db(path: Path) -> Path:
    con = duckdb.connect(str(path))
    con.execute("create schema raw")
    con.execute(
        "create table raw.journal_lines as select * from (values "
        "('JE1', '2025-01'), ('JE1', '2025-01'), ('JE2', '2025-02'), "
        "('JE2', '2025-02')) as t(je_id, period)"
    )
    con.execute("create table dim_account as select 1 as a union all select 2")
    con.execute(
        "create table fct_trial_balance_monthly as select * from (values "
        "('2025-01', 10000, 0), ('2025-01', 0, 10000), "
        "('2025-02', 2500, 0), ('2025-02', 0, 2500)) "
        "as t(period, debit_cents, credit_cents)"
    )
    con.execute(
        "create table rpt_income_statement_monthly as select * from (values "
        "('2025-01', 'REVENUE', 10000), ('2025-02', 'EXPENSES', 2500)) "
        "as t(period, report_section, amount_cents)"
    )
    con.execute(
        "create table rpt_balance_sheet_monthly as select * from (values "
        "('2025-01', 'ASSETS', 99999), ('2025-02', 'ASSETS', 7500), "
        "('2025-02', 'LIABILITIES', 2500), ('2025-02', 'EQUITY', 4000), "
        "('2025-02', 'EQUITY', 1000)) as t(period, report_section, amount_cents)"
    )
    for name, rows in {
        "rpt_ar_aging": "('2025-01-31', 'CURRENT', 1, 9, 99999), "
        "('2025-02-28', 'CURRENT', 1, 2, 1234567), "
        "('2025-02-28', 'OVER_90', 5, 1, -500)",
        "rpt_ap_aging": "('2025-02-28', 'CURRENT', 1, 3, 2500)",
    }.items():
        con.execute(
            f"create table {name} as select cast(month_end as date) as month_end, "
            "aging_bucket, bucket_order, invoice_count, open_cents from (values "
            f"{rows}) as t(month_end, aging_bucket, bucket_order, "
            "invoice_count, open_cents)"
        )
    con.execute(
        "create table fct_cash_bridge_monthly as select cast(month_end as date) "
        "as month_end, gl_cash_cents, bank_balance_cents, reconciling_cents, "
        "difference_cents, ties_to_bank from (values "
        "('2024-12-31', 5000, 5000, 0, 0, true), "
        "('2025-01-31', 10000, 10000, 0, 0, true), "
        "('2025-02-28', 7500, 7000, 400, 100, false)) as t(month_end, "
        "gl_cash_cents, bank_balance_cents, reconciling_cents, "
        "difference_cents, ties_to_bank)"
    )
    con.execute(
        "create table dq_test_summary as select * from (values "
        "('fail', 1), ('pass', 7)) as t(result, test_count)"
    )
    con.close()
    return path


def dummy_docs(path: Path) -> Path:
    path.write_text("<!doctype html><title>docs</title>", encoding="utf-8")
    return path


def test_money_and_count_formats() -> None:
    assert money(0) == "0.00"
    assert money(5) == "0.05"
    assert money(-500) == "-5.00"
    assert money(123456789) == "1,234,567.89"
    assert count(1432) == "1,432"


def test_table_escapes_text() -> None:
    html = table("a<b", ["x&y"], [["<script>"]])
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "a&lt;b" in html


def test_collect_reads_hand_derived_numbers(tmp_path: Path) -> None:
    data = collect(tiny_db(tmp_path / "tiny.duckdb"))
    assert data.line_count == 4
    assert data.entry_count == 2
    assert data.account_count == 2
    assert (data.first_period, data.last_period) == ("2025-01", "2025-02")
    assert data.last_month_end == "2025-02-28"
    assert dict(data.metrics) == {
        "revenue": 10000,
        "operating_expense": 2500,
        "net_income": 7500,
        "open_ar": 1234067,
        "open_ap": 2500,
        "ending_cash": 7500,
        "total_debits": 12500,
        "total_credits": 12500,
    }
    assert data.sheet == [("ASSETS", 7500), ("EQUITY", 5000), ("LIABILITIES", 2500)]


def test_pages_show_hand_derived_numbers(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    out = tmp_path / "site"
    write_site(db, out, dummy_docs(tmp_path / "docs.html"))
    home = (out / "index.html").read_text(encoding="utf-8")
    assert "<strong>4</strong> journal lines in <strong>2</strong> entries" in home
    assert "<strong>7</strong> dbt tests passed" in home
    assert "<strong>2 of 3</strong> month ends" in home
    walk = (out / "walkthrough.html").read_text(encoding="utf-8")
    for text in ["12,340.67", "125.00", "75.00", "<td>no</td>", "<td>1.00</td>"]:
        assert text in walk
    assert "Assets minus liabilities minus equity: 0.00" in walk
    assert "999.99" not in walk


def test_page_shows_an_unbalanced_sheet(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    con = duckdb.connect(str(db))
    con.execute(
        "update rpt_balance_sheet_monthly set amount_cents = 8000 "
        "where period = '2025-02' and report_section = 'ASSETS'"
    )
    con.close()
    out = tmp_path / "site"
    write_site(db, out, dummy_docs(tmp_path / "docs.html"))
    walk = (out / "walkthrough.html").read_text(encoding="utf-8")
    assert "Assets minus liabilities minus equity: 5.00" in walk


def test_page_shows_a_planted_break(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    con = duckdb.connect(str(db))
    con.execute(
        "update fct_trial_balance_monthly set credit_cents = 9000 "
        "where period = '2025-01' and credit_cents > 0"
    )
    con.close()
    out = tmp_path / "site"
    write_site(db, out, dummy_docs(tmp_path / "docs.html"))
    walk = (out / "walkthrough.html").read_text(encoding="utf-8")
    assert "<td>2025-01</td><td>100.00</td><td>90.00</td><td>10.00</td>" in walk
    assert "<td>2025-02</td><td>25.00</td><td>25.00</td><td>0.00</td>" in walk


def test_script_stops_when_a_command_fails() -> None:
    module = load_script()
    with pytest.raises(SystemExit):
        module.run(["false"], dict(os.environ))


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("site") / "out"
    code = load_script().main(["--out", str(out), "--months", "2"])
    assert code == 0
    return out


def test_script_writes_every_file(site: Path) -> None:
    for name in [*PAGES, "style.css", "dbt-docs/index.html"]:
        assert (site / name).is_file(), name
    assert (site / "dbt-docs" / "index.html").stat().st_size > 100000
    css = (ROOT / "src" / "ledgermart_dbt" / "site.css").read_text(encoding="utf-8")
    assert (site / "style.css").read_text(encoding="utf-8") == css
    assert "--color-accent" in css
    for name in PAGES:
        text = (site / name).read_text(encoding="utf-8")
        for target, _ in NAV:
            assert f'href="{target}"' in text, (name, target)


def test_pages_hold_the_golden_numbers(site: Path) -> None:
    gold = json.loads(GOLDEN.read_text(encoding="utf-8"))
    walk = (site / "walkthrough.html").read_text(encoding="utf-8")
    for period, row in gold["trial_balance_cents"].items():
        assert f"<td>{period}</td><td>{money(row['debit'])}</td>" in walk
    for period, cents in gold["net_income_cents"].items():
        assert re.search(
            rf"<td>{period}</td>(<td>[^<]*</td>){{2}}<td>{money(cents)}", walk
        )
    for day, cents in gold["ending_cash_cents"].items():
        assert f"<td>{day}</td><td>{money(cents)}</td>" in walk
    home = (site / "index.html").read_text(encoding="utf-8")
    lines = count(gold["row_counts"]["fct_gl_line"])
    assert f"<strong>{lines}</strong> journal lines" in home
    assert "<strong>2 of 2</strong> month ends" in home


class Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for key, value in attrs:
            if key in ("href", "src") and value:
                self.refs.append(value)
            if key == "id" and value:
                self.ids.add(value)


def test_links_resolve_and_are_local(site: Path) -> None:
    for name in PAGES:
        parser = Links()
        parser.feed((site / name).read_text(encoding="utf-8"))
        assert parser.refs, name
        for ref in parser.refs:
            assert not re.match(r"^[a-z]+:", ref) and not ref.startswith("//"), ref
            target, _, fragment = ref.partition("#")
            if target:
                assert (site / target).is_file(), (name, ref)
            else:
                assert fragment in parser.ids, (name, ref)


def test_no_external_urls_or_dashes_in_pages(site: Path) -> None:
    for name in [*PAGES, "style.css"]:
        text = (site / name).read_text(encoding="utf-8")
        assert not any(c in text for c in BAD), name
        assert "<script" not in text, name
        assert "@import" not in text, name
        assert not re.search(r"url\(\s*['\"]?(https?:)?//", text), name
        for url in re.findall(r"https?://[^\s<\"']+", text):
            assert url == "https://www.linkedin.com/in/mstuzunkan", (name, url)


def test_dbt_docs_file_embeds_package_macros(site: Path) -> None:
    text = (site / "dbt-docs" / "index.html").read_text(encoding="utf-8")
    assert "macro.dbt." in text
    assert "macro.dbt_utils." in text
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "site/dbt-docs/index.html" in notices
    assert "Copyright jQuery Foundation" in text
    assert "jQuery" in notices
    for owner, folder in (
        ("dbt-adapters", "dbt/include/global_project/"),
        ("dbt-duckdb", "dbt/include/duckdb/"),
        ("dbt-core", "dbt/task/docs/index.html"),
    ):
        files = metadata.files(owner)
        assert files and any(str(f).startswith(folder) for f in files), owner
        assert owner in notices
    classifiers = metadata.metadata("dbt-adapters").get_all("Classifier") or []
    assert "License :: OSI Approved :: Apache Software License" in classifiers
    assert "- dbt-adapters (installed with dbt-core): Apache Software" in notices


def test_pages_carry_notice_and_disclaimer(site: Path) -> None:
    for name in PAGES:
        text = (site / name).read_text(encoding="utf-8")
        assert "Synthetic data from synthbiz" in text, name
        assert "Decision support only" in text, name
        assert 'lang="en"' in text and "viewport" in text, name


def test_css_keeps_tokens_in_one_place() -> None:
    css = (ROOT / "src" / "ledgermart_dbt" / "site.css").read_text(encoding="utf-8")
    root = css.split("}", 1)[0]
    assert "--color-accent" in root and "--space-3" in root
    assert not re.search(r"#[0-9a-fA-F]{3,6}", css.split("}", 1)[1])


def serve(folder: Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(  # noqa: E731
        *a, directory=str(folder), **k
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, int(server.server_address[1])


def test_browser_check_desktop_and_phone(site: Path) -> None:
    tool = os.environ.get("BROWSER_CHECK_DIR", "")
    if (
        not tool
        or not (Path(tool) / "node_modules").is_dir()
        or not shutil.which("node")
    ):
        pytest.skip("set BROWSER_CHECK_DIR to a folder with playwright and node")
    server, port = serve(site)
    try:
        done = subprocess.run(
            [
                "node",
                str(ROOT / "tools" / "site_check.mjs"),
                f"http://127.0.0.1:{port}/",
                *PAGES,
            ],
            env={**os.environ, "BROWSER_CHECK_DIR": tool},
            capture_output=True,
            text=True,
        )
    finally:
        server.shutdown()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "RESULT: PASS" in done.stdout


def test_cash_row_keeps_column_order(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    out = tmp_path / "site"
    write_site(db, out, dummy_docs(tmp_path / "docs.html"))
    walk = (out / "walkthrough.html").read_text(encoding="utf-8")
    heads = "".join(
        f'<th scope="col">{h}</th>'
        for h in ["Month end", "GL cash", "Bank", "Reconciling", "Difference", "Ties"]
    )
    assert heads in walk
    late = "<tr><td>2025-02-28</td><td>75.00</td><td>70.00</td>"
    assert late + "<td>4.00</td><td>1.00</td><td>no</td></tr>" in walk
    early = "<tr><td>2025-01-31</td><td>100.00</td><td>100.00</td>"
    assert early + "<td>0.00</td><td>0.00</td><td>yes</td></tr>" in walk


class Current(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, bool]] = []
        self.in_nav = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        if tag == "nav":
            self.in_nav = True
        if tag == "a" and self.in_nav:
            self.links.append((str(found["href"]), found.get("aria-current") == "page"))

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav":
            self.in_nav = False


@pytest.mark.parametrize("name", PAGES)
def test_aria_current_marks_only_the_current_link(tmp_path: Path, name: str) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    out = tmp_path / "site"
    write_site(db, out, dummy_docs(tmp_path / "docs.html"))
    parser = Current()
    parser.feed((out / name).read_text(encoding="utf-8"))
    assert [target for target, _ in parser.links] == [t for t, _ in NAV]
    assert [target for target, marked in parser.links if marked] == [name]
