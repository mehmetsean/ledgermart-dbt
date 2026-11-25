import re
import shutil
import subprocess

import pytest

from ledgermart_dbt.pipeline import (
    MAX_MONTHS,
    PIPELINE_MIN_MONTHS,
    SEED,
    STEPS,
    make_parser,
)

from .dbt_helpers import ROOT

DOC = ROOT / "docs" / "orchestration.md"
RUN = 'py scripts/run_pipeline.py --work "w"'


def doc_rows() -> list[list[str]]:
    lines = DOC.read_text(encoding="utf-8").splitlines()
    table = [line for line in lines if line.startswith("|")]
    return [[c.strip(" `") for c in line.strip("|").split("|")] for line in table]


def test_doc_table_matches_the_steps() -> None:
    head, rule, *rows = doc_rows()
    assert head == ["Step", "Command", "Airflow task", "Dagster op", "Runs after"]
    assert rule == ["---"] * 5
    names = list(STEPS)
    expected = []
    for number, name in enumerate(names):
        command = f"python scripts/run_pipeline.py --work <folder> --steps {name}"
        task = name.replace("-", "_")
        before = names[number - 1] if number else "nothing"
        expected.append([name, command, task, task, before])
    assert rows == expected


def test_doc_says_no_scheduler_was_run() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert "No scheduler was run in this repo." in text


def test_doc_numbers_match_the_code() -> None:
    text = DOC.read_text(encoding="utf-8")
    args = make_parser().parse_args([])
    assert f"({args.months} months, {args.size} size, seed {SEED})" in text
    assert f"`--months` takes {PIPELINE_MIN_MONTHS} to {MAX_MONTHS}," in text
    sources = (ROOT / "models" / "staging" / "_sources.yml").read_text("utf-8")
    warn, error = re.findall(r"_after: \{count: (\d+), period: day\}", sources)
    assert f"more than {warn} day old and fails when it is more than {error} " in text


def dry_run(target: str) -> list[str]:
    if shutil.which("make") is None:
        pytest.skip("make not available")
    command = ["make", "-n", "--no-print-directory", target, "PYTHON=py", "WORK=w"]
    done = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, check=True, timeout=60
    )
    return done.stdout.splitlines()


DATA = f"{RUN} --steps generate load-raw"
BUILD = f"{RUN} --steps snapshot source-freshness build"
DOCS = f"{RUN} --steps docs-generate"


@pytest.mark.parametrize(
    "target,lines",
    [
        ("data", [DATA]),
        ("build", [DATA, BUILD]),
        ("docs", [DATA, BUILD, DOCS]),
        ("all", [RUN]),
        ("test", ["py -m pytest"]),
        ("bench", ['mkdir -p "w"', 'py scripts/benchmark.py --out "w/benchmark.md"']),
    ],
)
def test_make_target_runs_these_commands(target: str, lines: list[str]) -> None:
    assert [line.rstrip() for line in dry_run(target)] == lines
