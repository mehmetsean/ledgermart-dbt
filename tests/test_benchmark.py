import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import duckdb
import pytest

from ledgermart_dbt.benchmark import (
    NAIVE_INCOME,
    NAIVE_SHEET,
    NAIVE_TRIAL,
    REPORTS,
    BenchmarkMismatch,
    Case,
    Result,
    check_equal,
    fetch,
    measure,
    median_seconds,
    parse_cases,
    plural,
    reading,
    table,
    verify,
)

from .dbt_helpers import ROOT


def tiny_db(path: Path) -> Path:
    con = duckdb.connect(str(path))
    con.execute("create schema raw")
    con.execute(
        "create table raw.chart_of_accounts as select * from (values "
        "('1000', 'ASSET'), ('2000', 'LIABILITY'), ('3000', 'EQUITY'), "
        "('4000', 'REVENUE'), ('6000', 'EXPENSE')) as t(account_id, account_type)"
    )
    con.execute(
        "create table raw.journal_lines as select * from (values "
        "('2025-01-05', '2025-01', '1000', 10000, 0), "
        "('2025-01-05', '2025-01', '4000', 0, 10000), "
        "('2025-02-10', '2025-02', '6000', 2500, 0), "
        "('2025-02-10', '2025-02', '1000', 0, 2500)) "
        "as t(posting_date, period, account_id, debit_cents, credit_cents)"
    )
    con.close()
    return path


def test_naive_trial_balance_matches_hand_derived_rows(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    rows = fetch(db, NAIVE_TRIAL)
    assert len(rows) == 10
    by_key = {(row[0], row[1]): row[3:] for row in rows}
    assert by_key[("1000", "2025-01")] == (0, 10000, 0, 10000)
    assert by_key[("1000", "2025-02")] == (10000, 0, 2500, 7500)
    assert by_key[("6000", "2025-01")] == (0, 0, 0, 0)
    assert by_key[("6000", "2025-02")] == (0, 2500, 0, 2500)
    assert str(rows[0][2]) == "2025-01-31"
    assert str(rows[1][2]) == "2025-02-28"


def test_naive_statements_match_hand_derived_rows(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    income = {(r[0], r[1]): r[3:] for r in fetch(db, NAIVE_INCOME)}
    assert len(income) == 4
    assert income[("4000", "2025-01")] == ("REVENUE", 10000)
    assert income[("4000", "2025-02")] == ("REVENUE", 0)
    assert income[("6000", "2025-02")] == ("EXPENSES", 2500)
    sheet = {(r[0], r[1]): r[3:] for r in fetch(db, NAIVE_SHEET)}
    assert len(sheet) == 8
    assert sheet[("1000", "2025-02")] == ("ASSETS", 7500)
    assert sheet[("2000", "2025-02")] == ("LIABILITIES", 0)
    assert sheet[("NET_INCOME_TO_DATE", "2025-01")] == ("EQUITY", 10000)
    assert sheet[("NET_INCOME_TO_DATE", "2025-02")] == ("EQUITY", 7500)


def test_check_equal_accepts_equal_rows() -> None:
    check_equal("x", [(1, "a")], [(1, "a")])


def test_check_equal_names_the_first_different_row() -> None:
    with pytest.raises(BenchmarkMismatch, match=r"x: row 1 differs"):
        check_equal("x", [(1,), (2,)], [(1,), (3,)])


def test_check_equal_rejects_a_different_row_count() -> None:
    with pytest.raises(BenchmarkMismatch, match=r"x: 2 rows vs 1 rows"):
        check_equal("x", [(1,), (2,)], [(1,)])


def test_median_seconds_takes_the_middle_run() -> None:
    ticks = iter([0.0, 5.0, 10.0, 11.0, 20.0, 29.0])
    assert median_seconds(lambda: None, 3, lambda: next(ticks)) == 5.0


def test_median_seconds_accepts_100_runs() -> None:
    calls: list[int] = []
    median_seconds(lambda: calls.append(1), 100, lambda: 0.0)
    assert len(calls) == 100


@pytest.mark.parametrize("runs", [0, -1, 101, 2.5, True])
def test_median_seconds_rejects_runs_outside_1_to_100(runs: int) -> None:
    calls: list[int] = []
    text = "runs must be a whole number from 1 to 100"
    with pytest.raises(ValueError, match=re.escape(text)):
        median_seconds(lambda: calls.append(1), runs)
    assert calls == []


def test_layered_marts_equal_the_naive_queries(built: dict[str, Path]) -> None:
    counts = verify(built["db"])
    assert set(counts) == {r.name for r in REPORTS}
    assert all(count > 0 for count in counts.values())


def test_planted_change_in_a_mart_fails(built: dict[str, Path], tmp_path: Path) -> None:
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    con = duckdb.connect(str(db))
    con.execute(
        "update rpt_income_statement_monthly set amount_cents = amount_cents + 1 "
        "where account_id = (select min(account_id) "
        "from rpt_income_statement_monthly) and period = (select min(period) "
        "from rpt_income_statement_monthly)"
    )
    con.close()
    with pytest.raises(BenchmarkMismatch, match="income statement: row 0 differs"):
        verify(db)


def test_planted_change_in_raw_data_fails(
    built: dict[str, Path], tmp_path: Path
) -> None:
    db = tmp_path / "copy.duckdb"
    shutil.copyfile(built["db"], db)
    con = duckdb.connect(str(db))
    con.execute(
        "update raw.journal_lines set debit_cents = debit_cents + 1 "
        "where line_id = (select min(line_id) from raw.journal_lines)"
    )
    con.close()
    with pytest.raises(BenchmarkMismatch, match="trial balance"):
        verify(db)


def test_measure_returns_one_result_per_report(loaded: Path, tmp_path: Path) -> None:
    results = measure(loaded, tmp_path, 1)
    assert [r.report for r in results] == [r.name for r in REPORTS]
    for result in results:
        assert result.rows > 0
        assert result.build_s > 0
        assert 0 < result.models_s <= result.build_s
        assert result.read_s > 0
        assert result.naive_s > 0


def test_measure_takes_relative_paths(
    loaded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shutil.copyfile(loaded, tmp_path / "copy.duckdb")
    monkeypatch.chdir(tmp_path)
    results = measure(Path("copy.duckdb"), Path("rel"), 1)
    assert [r.report for r in results] == [r.name for r in REPORTS]
    assert (tmp_path / "rel" / "r0" / "built.duckdb").is_file()


def test_table_has_a_header_and_one_line_per_result() -> None:
    result = Result("trial balance", 12, 1.5, 0.25, 0.001, 0.01)
    text = table("2 months, size small", 300, [result])
    assert text.startswith("### 2 months, size small, 300 journal lines")
    assert "| trial balance | 12 | 1.500 | 0.250 | 0.0010 | 0.0100 |" in text
    assert text.count("\n") == 5


def test_script_writes_the_benchmark_file(tmp_path: Path) -> None:
    out = tmp_path / "new" / "benchmark.md"
    command = [sys.executable, str(ROOT / "scripts" / "benchmark.py")]
    command += ["--cases", "1:small", "--runs", "1", "--out", str(out)]
    subprocess.run(command, check=True, capture_output=True, cwd=tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "Synthetic data from synthbiz" in text
    assert "### 1 month, size small, " in text
    for report in REPORTS:
        assert f"| {report.name} |" in text


def bench_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "bench_script", ROOT / "scripts" / "benchmark.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_repeated_cases_add_up_and_the_default_stays() -> None:
    module = bench_script()
    parser = module.make_parser()
    args = parser.parse_args(["--cases", "1:small", "--cases", "12:large"])
    assert module.cases(args) == ["1:small", "12:large"]
    assert module.cases(parser.parse_args([])) == module.CASES


def test_recorded_command_keeps_the_options() -> None:
    module = bench_script()
    given = ["--cases", "1:small", "--runs", "5", "--machine", "A chip, 8 GB"]
    text = module.commands(module.make_parser().parse_args(given))
    assert (
        "4. `python scripts/benchmark.py --cases 1:small --runs 5 "
        "--machine 'A chip, 8 GB'`" in text
    )
    plain = module.commands(module.make_parser().parse_args([]))
    assert "4. `python scripts/benchmark.py`" in plain


@pytest.mark.parametrize(
    "runs", ["0", "-2", "x", "", "101", "1.5", "1_0", " 2", "+1", "\uff12"]
)
def test_runs_outside_1_to_100_is_a_clean_usage_error(
    runs: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        bench_script().make_parser().parse_args(["--runs", runs])
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "--runs: must be a whole number from 1 to 100\n" in err
    assert "Traceback" not in err


@pytest.mark.parametrize(("runs", "value"), [("1", 1), ("100", 100), ("007", 7)])
def test_runs_from_1_to_100_is_accepted(runs: str, value: int) -> None:
    args = bench_script().make_parser().parse_args(["--runs", runs])
    assert args.runs == value


def test_out_expands_a_leading_tilde(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    args = bench_script().make_parser().parse_args(["--out", "~/new/b.md"])
    assert args.out == tmp_path / "new" / "b.md"


def test_committed_benchmark_file_holds_the_script_text() -> None:
    module = bench_script()
    text = (ROOT / "docs" / "benchmark.md").read_text(encoding="utf-8")
    found = re.search(r"^Machine: (.*), \w+ \w+, Python [\d.]+\.$", text, re.M)
    assert found is not None
    args = module.make_parser().parse_args(["--machine", found[1]])
    assert module.commands(args) in text
    runs = re.findall(r"median of (\d+) runs", text)
    assert len(runs) == 1
    cases = parse_cases(text)
    assert len(cases) == 4 and all(len(c.results) == 3 for c in cases)
    assert text.endswith(reading(cases, int(runs[0])))
    assert module.CASES == ["1:small", "12:small", "12:large", "36:large"]
    for case in module.CASES:
        months, size = case.split(":")
        assert f"### {plural(int(months), 'month')}, size {size}, " in text


def test_committed_reading_numbers_match_the_tables() -> None:
    text = (ROOT / "docs" / "benchmark.md").read_text(encoding="utf-8")
    rows = re.findall(
        r"^\| (?:trial balance|income statement|balance sheet) \|(.*)$", text, re.M
    )
    cells = [[float(c) for c in row.strip().strip("|").split("|")] for row in rows]
    build = [c[1] for c in cells]
    read = [c[3] * 1000 for c in cells]
    naive = [c[4] * 1000 for c in cells]
    gap = max(abs(c[3] - c[4]) * 1000 for c in cells)
    part = text.split("\n## Reading\n")[1]
    assert f"between {min(read):.1f} and {max(read):.1f} ms" in part
    assert f"between {min(naive):.1f} and {max(naive):.1f} ms" in part
    assert f"about {gap:.1f} ms in the tables above" in part
    assert f"between {min(build):.1f} and {max(build):.1f} s," in part
    assert f"at or below {max(naive):.1f} ms." in part
    assert "slower than the naive query in every row" in part
    assert all(c[1] > c[4] for c in cells)


def two_cases() -> list[Case]:
    small = Case(
        100,
        (
            Result("trial balance", 5, 4.04, 0.3, 0.0101, 0.0150),
            Result("balance sheet", 3, 3.96, 0.3, 0.0200, 0.0120),
        ),
    )
    large = Case(900, (Result("trial balance", 9, 6.26, 0.5, 0.0090, 0.0310),))
    return [small, large]


def test_reading_uses_hand_derived_numbers() -> None:
    text = reading(two_cases(), 3)
    assert "slower than the naive query in every row." in text
    assert (
        "between 9.0 and 20.0 ms and the naive query between 12.0 and 31.0 ms" in text
    )
    assert "about 22.0 ms in the tables above" in text
    assert "Across 100 to 900 journal lines" in text
    assert "between 4.0 and 6.3 s," in text
    assert "and 2 sizes on one machine" in text
    assert "at or below 31.0 ms." in text
    assert "one seed, 3 runs." in text
    claim = "| A fresh layered build is slower than the naive query at these sizes"
    assert f"{claim} | measured |" in text


def test_reading_counts_rows_where_the_build_is_not_slower() -> None:
    case = Case(10, (Result("trial balance", 1, 0.001, 0.0, 0.001, 0.002),))
    text = reading([*two_cases(), case], 1)
    assert "slower than the naive query in 3 of 4 rows." in text
    assert "| not true in every row |" in text
    assert "one seed, 1 run." in text
    assert "At the 3 sizes tested" in text


def test_reading_rejects_no_rows() -> None:
    with pytest.raises(ValueError, match="^no benchmark rows$"):
        reading([Case(10, ())], 3)


@pytest.mark.parametrize(
    ("count", "word", "said"),
    [(1, "month", "1 month"), (0, "run", "0 runs"), (12, "month", "12 months")],
)
def test_plural(count: int, word: str, said: str) -> None:
    assert plural(count, word) == said


def test_parse_cases_reads_back_the_tables() -> None:
    cases = two_cases()
    text = "\n".join(
        table(f"{n} months, size small", c.journal_lines, list(c.results))
        for n, c in enumerate(cases)
    )
    back = parse_cases("# Benchmark\n\n" + text)
    assert [c.journal_lines for c in back] == [100, 900]
    assert back[1].results == (Result("trial balance", 9, 6.26, 0.5, 0.009, 0.031),)
    assert back[0].results[1] == Result("balance sheet", 3, 3.96, 0.3, 0.02, 0.012)
