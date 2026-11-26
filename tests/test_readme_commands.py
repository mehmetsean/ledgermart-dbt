import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb

from ledgermart_dbt.loader import load_raw
from ledgermart_dbt.pipeline import DEFAULT_MONTHS, DEFAULT_SIZE, generate_command

from .dbt_helpers import DBT, ROOT, copy_project, run_dbt

README = (ROOT / "README.md").read_text(encoding="utf-8")
LINES = (
    "select line_id, je_id, debit_cents, credit_cents from {} order by line_id, je_id"
)


def generate(folder: Path, seed: str, months: str) -> Path:
    command = [sys.executable, "-P", "-m", "synthbiz", "generate", "--seed", seed]
    command += ["--months", months, "--size", "small", "--out", str(folder)]
    subprocess.run(command, check=True, capture_output=True)
    return folder


def test_readme_generate_and_load_commands_run(tmp_path: Path) -> None:
    found = re.search(r"`(python -P -m synthbiz generate [^`]+)`", README)
    load = re.search(r"`python (scripts/load_raw\.py [^`<]+)`", README)
    assert found is not None and load is not None
    words = shlex.split(found[1])
    expected = generate_command(Path("build/data"), DEFAULT_MONTHS, DEFAULT_SIZE)
    assert words[1:] == expected[1:]
    for command in (words[1:], [str(ROOT / load[1].split()[0]), *load[1].split()[1:]]):
        subprocess.run(
            [sys.executable, *command], cwd=tmp_path, check=True, capture_output=True
        )
    con = duckdb.connect(str(tmp_path / "ledgermart.duckdb"), read_only=True)
    count = con.execute("select count(*) from raw.journal_lines").fetchall()
    con.close()
    assert count[0][0] > 0


def lines(db: Path, table: str) -> list[tuple[object, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    found = con.execute(LINES.format(table)).fetchall()
    con.close()
    return found


def history(db: Path) -> set[tuple[object, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    found = con.execute("select vendor_id, dbt_valid_from from snap_vendor").fetchall()
    con.close()
    return set(found)


def test_another_data_set_needs_a_full_refresh(
    built: dict[str, Path], tmp_path: Path
) -> None:
    assert "dbt build --full-refresh --profiles-dir profiles/duckdb" in README
    db = tmp_path / built["db"].name
    shutil.copyfile(built["db"], db)
    old = history(db)
    assert old
    load_raw(generate(tmp_path / "other", "2", "1"), db)
    run_dbt("run --select +fct_gl_line", db, tmp_path)
    assert lines(db, "fct_gl_line") != lines(db, "raw.journal_lines")
    results = run_dbt("build --full-refresh", db, tmp_path)
    assert results["exit"] == "0", results["out"]
    assert lines(db, "fct_gl_line") == lines(db, "raw.journal_lines")
    assert old < history(db)


def test_readme_by_hand_commands_build_the_models(tmp_path: Path) -> None:
    part = README.split("To run the models by hand")[1].split("If you load")[0]
    assert "`. .venv/bin/activate`" in part
    commands = re.findall(r"^\d\. `([^`]+)`$", part, re.M)
    assert commands[-1] == "dbt build --profiles-dir profiles/duckdb"
    assert len(commands) == 3
    project = copy_project(tmp_path / "project")
    for name in ("profiles", "scripts", "snapshots"):
        shutil.copytree(ROOT / name, project / name)
    tools = {"python": sys.executable, "dbt": str(DBT)}
    env = {"PATH": str(DBT.parent), "DBT_SEND_ANONYMOUS_USAGE_STATS": "false"}
    for command in commands:
        words = shlex.split(command)
        done = subprocess.run(
            [tools[words[0]], *words[1:]],
            cwd=project,
            env=env,
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stdout + done.stderr
    db = project / "ledgermart.duckdb"
    built = lines(db, "fct_gl_line")
    assert built and built == lines(db, "raw.journal_lines")


def test_every_test_file_named_in_the_readme_exists() -> None:
    names = re.findall(r"tests/test_\w+\.py", README)
    assert len(names) > 3
    for name in names:
        assert (ROOT / name).is_file(), name
