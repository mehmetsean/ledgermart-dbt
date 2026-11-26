import os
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


def dry_run(
    target: str, *settings: str, environment: dict[str, str] | None = None
) -> list[str]:
    if shutil.which("make") is None:
        pytest.skip("make not available")
    drop = {"MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "PYTHON", "WORK"}
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update(environment or {})
    command = ["make", "-n", "--no-print-directory", target, *settings]
    done = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return [line.rstrip() for line in done.stdout.splitlines()]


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
        ("bench", ['test -n "w"', 'py scripts/benchmark.py --out "w/benchmark.md"']),
    ],
)
def test_make_target_runs_these_commands(target: str, lines: list[str]) -> None:
    assert dry_run(target, "PYTHON=py", "WORK=w") == lines


DEFAULT_RUN = '.venv/bin/python scripts/run_pipeline.py --work "build/pipeline"'


def test_make_default_python_and_work_folder() -> None:
    assert dry_run("all") == [DEFAULT_RUN]


def test_environment_does_not_redirect_make() -> None:
    environment = {"WORK": "elsewhere", "PYTHON": "other"}
    assert dry_run("all", environment=environment) == [DEFAULT_RUN]


def test_make_setup_commands() -> None:
    assert dry_run("setup") == [
        "uv venv --clear .venv",
        'uv pip install --python .venv/bin/python -e ".[dev,dbt]"',
        ".venv/bin/dbt deps",
    ]


def test_make_check_command() -> None:
    assert dry_run("check") == [". .venv/bin/activate && scripts/check_all.sh"]


def test_make_bench_refuses_a_blank_work_folder() -> None:
    assert dry_run("bench", "PYTHON=py", "WORK=  ")[0] == 'test -n ""'


def built_list(name: str) -> str:
    text = (ROOT / name).read_text(encoding="utf-8")
    found = re.search(r"^Status: (.*?) are built \(see README\)", text, re.M)
    assert found is not None
    return found.group(1)


def test_design_and_spec_status_list_the_same_pieces() -> None:
    assert "the benchmark" in built_list("docs/design.md")
    assert built_list("docs/design.md") == built_list("docs/spec.md")


def test_documented_partial_test_runs_skip_the_coverage_gate() -> None:
    found = 0
    paths = [ROOT / "README.md", ROOT / "DATA.md", *(ROOT / "docs").rglob("*.md")]
    for path in paths:
        for command in re.findall(r"`(pytest [^`]+)`", path.read_text("utf-8")):
            found += 1
            assert "--no-cov" in command, (path.name, command)
    assert found >= 3
