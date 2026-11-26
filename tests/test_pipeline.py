import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from itertools import count
from pathlib import Path

import duckdb
import pytest

from ledgermart_dbt import pipeline
from ledgermart_dbt.loader import load_raw
from ledgermart_dbt.pipeline import Config, StepError

from .dbt_helpers import ROOT

ORDER = [
    "generate",
    "load-raw",
    "snapshot",
    "source-freshness",
    "build",
    "docs-generate",
]


def recorder(
    seen: list[str], errors: dict[str, BaseException]
) -> dict[str, Callable[[Config], None]]:
    def make(name: str) -> Callable[[Config], None]:
        def step(config: Config) -> None:
            seen.append(name)
            if name in errors:
                raise errors[name]

        return step

    return {name: make(name) for name in ORDER}


def ticks() -> Callable[[], float]:
    numbers = count()
    return lambda: float(next(numbers))


def config(work: Path, months: int = 1) -> Config:
    return Config(work, months, "small")


def test_steps_are_in_the_planned_order() -> None:
    assert list(pipeline.STEPS) == ORDER


def test_each_step_prints_one_timing_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[str] = []
    code = pipeline.run_steps(
        config(tmp_path), ORDER, recorder(seen, {}), clock=ticks()
    )
    assert code == 0
    assert seen == ORDER
    lines = capsys.readouterr().out.splitlines()
    assert lines[:-1] == [f"step {name}: ok in 1.0 s" for name in ORDER]
    assert lines[-1] == "pipeline: ok, steps: 6, total 13.0 s"


def test_chosen_steps_run_in_pipeline_order_once(tmp_path: Path) -> None:
    seen: list[str] = []
    names = ["build", "generate", "build"]
    assert pipeline.run_steps(config(tmp_path), names, recorder(seen, {})) == 0
    assert seen == ["generate", "build"]


@pytest.mark.parametrize("position", range(len(ORDER)))
def test_first_failure_stops_the_run_with_its_code(
    position: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[str] = []
    name = ORDER[position]
    steps = recorder(seen, {name: StepError(7, "command failed: x")})
    code = pipeline.run_steps(config(tmp_path), ORDER, steps, clock=ticks())
    assert code == 7
    assert seen == ORDER[: position + 1]
    out = capsys.readouterr()
    assert out.out.splitlines()[-1] == f"step {name}: failed (exit 7) after 1.0 s"
    assert "pipeline:" not in out.out
    assert out.err == f"step {name}: command failed: x\n"


def test_other_errors_exit_one_with_escaped_short_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[str] = []
    error = ValueError("bad\x1b[31m\u202e" + "a" * 2000)
    steps = recorder(seen, {"load-raw": error})
    assert pipeline.run_steps(config(tmp_path), ORDER, steps) == 1
    assert seen == ["generate", "load-raw"]
    err = capsys.readouterr().err
    assert err.startswith("step load-raw: ValueError: bad\\x1b[31m\\u202e")
    assert len(err) < 600
    assert err.endswith("(cut)\n")


def test_interrupt_is_not_turned_into_an_exit_code(tmp_path: Path) -> None:
    seen: list[str] = []
    steps = recorder(seen, {"snapshot": KeyboardInterrupt()})
    with pytest.raises(KeyboardInterrupt):
        pipeline.run_steps(config(tmp_path), ORDER, steps)
    assert seen == ORDER[:3]


def test_run_passes_on_the_exit_code_of_the_command() -> None:
    command = [sys.executable, "-c", "raise SystemExit(3)"]
    message = re.escape(f"command failed: {' '.join(command)}")
    with pytest.raises(StepError, match=message) as stop:
        pipeline.run(command, {})
    assert stop.value.code == 3


def test_run_turns_a_signal_into_exit_one() -> None:
    script = "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"
    with pytest.raises(StepError, match=re.escape(script)) as stop:
        pipeline.run([sys.executable, "-c", script], {})
    assert stop.value.code == 1


def test_dbt_steps_call_these_commands_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []
    envs: list[dict[str, str]] = []
    sites: list[tuple[Path, Path, Path]] = []

    def fake_run(command: list[str], env: dict[str, str]) -> None:
        calls.append(command[1:])
        envs.append(env)

    def fake_site(db: Path, out: Path, docs: Path) -> list[Path]:
        sites.append((db, out, docs))
        return []

    monkeypatch.setattr(pipeline, "run", fake_run)
    monkeypatch.setattr(pipeline, "write_site", fake_site)
    monkeypatch.setenv("PATH", "/somewhere/bin")
    names = ORDER[2:]
    assert pipeline.run_steps(config(tmp_path), names) == 0
    assert calls == [
        ["run", "--select", "stg_vendors"],
        ["snapshot"],
        ["source", "freshness"],
        ["build", "--full-refresh"],
        ["docs", "generate", "--static"],
    ]
    db = tmp_path / "pipeline.duckdb"
    bin_folder = str(Path(sys.executable).parent)
    expected = {
        "PATH": bin_folder + os.pathsep + "/somewhere/bin",
        "LEDGERMART_DB": str(db),
        "DBT_PROJECT_DIR": str(ROOT),
        "DBT_PROFILES_DIR": str(ROOT / "profiles" / "duckdb"),
        "DBT_TARGET_PATH": str(tmp_path / "target"),
        "DBT_LOG_PATH": str(tmp_path / "logs"),
        "DBT_PARTIAL_PARSE": "false",
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    }
    assert envs == [expected] * 5
    html = tmp_path / "target" / "static_index.html"
    assert sites == [(db, tmp_path / "site", html)]


def test_generate_can_run_twice_in_its_own_folder(tmp_path: Path) -> None:
    (tmp_path / "source").mkdir()
    pipeline.generate(config(tmp_path))
    first = (tmp_path / "source" / "journal_lines.csv").read_bytes()
    pipeline.generate(config(tmp_path, months=2))
    assert len((tmp_path / "source" / "journal_lines.csv").read_bytes()) > len(first)


@pytest.mark.parametrize("extra", ["schema.json", "notes.txt", ".DS_Store"])
def test_generate_leaves_a_folder_it_did_not_make(extra: str, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / extra).write_text("mine", encoding="utf-8")
    for _ in range(2):
        with pytest.raises(StepError, match="^command failed: ") as stop:
            pipeline.generate(config(tmp_path))
        assert stop.value.code == 1
    assert [p.name for p in source.iterdir()] == [extra]
    assert (source / extra).read_text(encoding="utf-8") == "mine"


@pytest.mark.parametrize("value", [None, ""])
def test_dbt_path_has_no_empty_entry(
    value: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if value is None:
        monkeypatch.delenv("PATH", raising=False)
    else:
        monkeypatch.setenv("PATH", value)
    env = pipeline.dbt_env(tmp_path / "db", tmp_path)
    assert env["PATH"] == str(Path(sys.executable).parent)


def fake_synthbiz(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []
    monkeypatch.setattr(pipeline, "run", lambda command, env: calls.append(command))
    return calls


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest() + "\n"


def test_the_marker_holds_the_manifest_hash(tmp_path: Path) -> None:
    pipeline.generate(config(tmp_path))
    marker = (tmp_path / "source.owner").read_text(encoding="utf-8")
    assert marker == digest(tmp_path / "source" / "manifest.json")
    pipeline.generate(config(tmp_path, months=2))
    again = (tmp_path / "source.owner").read_text(encoding="utf-8")
    assert again == digest(tmp_path / "source" / "manifest.json")
    assert again != marker


def test_a_failed_first_generate_writes_no_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(command: list[str], env: dict[str, str]) -> None:
        raise StepError(1, "command failed: x")

    monkeypatch.setattr(pipeline, "run", fail)
    with pytest.raises(StepError, match=re.escape("command failed: x")):
        pipeline.generate(config(tmp_path))
    assert not (tmp_path / "source.owner").exists()


@pytest.mark.parametrize(
    "manifest,marker",
    [
        (None, "anything\n"),
        ('{"synthetic": true}', None),
        ('{"synthetic": true}', "source/ is written by run_pipeline.py\n"),
        ('{"synthetic": true}', "0" * 64 + "\n"),
        ('{"synthetic": false}', "match"),
        ('{"synthetic": "true"}', "match"),
        ('{"synthetic": 1}', "match"),
        ("{}", "match"),
        ("[true]", "match"),
        ("not json", "match"),
    ],
)
def test_a_marker_over_foreign_content_gets_no_force(
    manifest: str | None,
    marker: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def refuse(command: list[str], env: dict[str, str]) -> None:
        calls.append(command)
        raise StepError(1, "command failed: x")

    monkeypatch.setattr(pipeline, "run", refuse)
    source = tmp_path / "source"
    source.mkdir()
    (source / "vendors.csv").write_text("mine", encoding="utf-8")
    if manifest is not None:
        (source / "manifest.json").write_text(manifest, encoding="utf-8")
    if marker == "match":
        marker = digest(source / "manifest.json")
    if marker is not None:
        (tmp_path / "source.owner").write_text(marker, encoding="utf-8")
    with pytest.raises(StepError, match=re.escape("command failed: x")):
        pipeline.generate(config(tmp_path))
    assert len(calls) == 1
    assert "--force" not in calls[0]
    owner = tmp_path / "source.owner"
    assert (owner.read_text(encoding="utf-8") if owner.exists() else None) == marker


def test_a_matching_marker_gets_force(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake_synthbiz(monkeypatch)
    source = tmp_path / "source"
    source.mkdir()
    manifest = source / "manifest.json"
    manifest.write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    (tmp_path / "source.owner").write_text(digest(manifest), encoding="utf-8")
    pipeline.generate(config(tmp_path))
    assert calls[0][-1] == "--force"


def test_a_stale_marker_does_not_replace_foreign_files(tmp_path: Path) -> None:
    pipeline.generate(config(tmp_path))
    source = tmp_path / "source"
    for path in source.iterdir():
        path.unlink()
    (source / "vendors.csv").write_text("mine", encoding="utf-8")
    (source / "manifest.json").write_text('{"synthetic": true}', encoding="utf-8")
    with pytest.raises(StepError, match="^command failed: "):
        pipeline.generate(config(tmp_path))
    assert (source / "vendors.csv").read_text(encoding="utf-8") == "mine"


def test_a_later_run_replaces_edited_source_files(tmp_path: Path) -> None:
    pipeline.generate(config(tmp_path))
    vendors = tmp_path / "source" / "vendors.csv"
    first = vendors.read_bytes()
    vendors.write_text("edited", encoding="utf-8")
    note = tmp_path / "source" / "notes.txt"
    note.write_text("mine", encoding="utf-8")
    parquet = tmp_path / "source" / "vendors.parquet"
    parquet.write_text("mine", encoding="utf-8")
    pipeline.generate(config(tmp_path))
    assert vendors.read_bytes() == first
    assert not parquet.exists()
    assert note.read_text(encoding="utf-8") == "mine"


def test_synthbiz_is_not_imported_from_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    planted = tmp_path / "synthbiz"
    planted.mkdir()
    (planted / "__init__.py").write_text("", encoding="utf-8")
    code = "open('planted-ran', 'w').close()\n"
    (planted / "__main__.py").write_text(code, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    pipeline.generate(config(tmp_path / "work"))
    assert not (tmp_path / "planted-ran").exists()
    assert (tmp_path / "work" / "source" / "manifest.json").is_file()


def test_every_synthbiz_call_in_the_repo_is_isolated() -> None:
    found = 0
    for folder in ("src", "scripts", "tests"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            calls = re.findall(r'((?:"-P",\s*)?)"-m",\s*"synthbiz"', text)
            assert all(calls), path
            found += len(calls)
    assert found > 5


def capture(monkeypatch: pytest.MonkeyPatch) -> list[Config]:
    seen: list[Config] = []
    steps = {name: seen.append for name in ORDER}
    monkeypatch.setattr(pipeline, "STEPS", steps)
    return seen


def test_main_makes_a_relative_work_folder_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = capture(monkeypatch)
    monkeypatch.chdir(tmp_path)
    assert pipeline.main(["--work", "a/b"]) == 0
    assert len(seen) == 6
    assert seen[0] == Config(tmp_path.resolve() / "a" / "b", 12, "small")
    assert (tmp_path / "a" / "b").is_dir()


def test_main_default_work_folder_is_new_and_kept(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = capture(monkeypatch)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    assert pipeline.main([]) == 0
    assert pipeline.main([]) == 0
    first, second = seen[0].work, seen[-1].work
    assert first != second
    assert first.parent == second.parent == tmp_path.resolve()
    assert first.is_dir() and second.is_dir()
    assert f"work folder: {first}" in capsys.readouterr().out


@pytest.mark.parametrize("months", [2, 60])
def test_main_passes_months_size_and_steps(
    months: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = capture(monkeypatch)
    args = ["--work", str(tmp_path), "--months", str(months), "--size", "medium"]
    assert pipeline.main([*args, "--steps", "build", "load-raw"]) == 0
    assert [(c.months, c.size) for c in seen] == [(months, "medium")] * 2


def test_repeated_steps_options_add_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(pipeline, "STEPS", recorder(seen, {}))
    args = ["--work", str(tmp_path), "--steps", "build", "--steps", "load-raw"]
    assert pipeline.main(args) == 0
    assert seen == ["load-raw", "build"]
    seen.clear()
    assert pipeline.main(["--work", str(tmp_path)]) == 0
    assert seen == ORDER


@pytest.mark.parametrize("char", ["*", "?", "[", "]", "#", "\\"])
@pytest.mark.parametrize("place", ["last", "parent", "link", "temp"])
def test_main_refuses_special_characters_in_the_work_path(
    char: str,
    place: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = capture(monkeypatch)
    odd = tmp_path / f"a{char}b"
    args = ["--work", str(odd)]
    if place == "parent":
        args = ["--work", str(odd / "work")]
    if place == "link":
        odd.mkdir()
        (tmp_path / "plain").symlink_to(odd)
        args = ["--work", str(tmp_path / "plain" / "work")]
    if place == "temp":
        odd.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(odd))
        args = []
    before = sorted(tmp_path.rglob("*"))
    assert pipeline.main(args) == 1
    assert seen == []
    out = capsys.readouterr()
    assert out.out == ""
    start = "pipeline failed: work path must not contain * ? [ ] # or a backslash: "
    assert out.err.startswith(start)
    assert sorted(tmp_path.rglob("*")) == before


def test_main_expands_a_leading_tilde(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = capture(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert pipeline.main(["--work", "~/run"]) == 0
    assert seen[0].work == tmp_path.resolve() / "home" / "run"
    assert not (tmp_path / "~").exists()


@pytest.mark.parametrize("nested", ["logs/dbt.log", "target/run/deep"])
@pytest.mark.parametrize("kind", ["file", "folder", "dangling"])
def test_main_refuses_a_link_below_an_output_folder(
    nested: str,
    kind: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = capture(monkeypatch)
    other = tmp_path / "other"
    other.mkdir()
    (other / "file").write_text("mine", encoding="utf-8")
    work = tmp_path / "work"
    link = work / nested
    link.parent.mkdir(parents=True)
    aim = {"file": "file", "folder": ".", "dangling": "none"}[kind]
    link.symlink_to(other / aim)
    assert pipeline.main(["--work", str(work)]) == 1
    assert seen == []
    err = capsys.readouterr().err
    assert err == f"pipeline failed: linked work path: {nested}\n"
    assert [p.name for p in other.iterdir()] == ["file"]
    assert (other / "file").read_text(encoding="utf-8") == "mine"


@pytest.mark.parametrize("folder", ["source", "site", "pipeline.duckdb.tmp"])
def test_main_refuses_a_link_in_the_other_output_folders(
    folder: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = capture(monkeypatch)
    (tmp_path / folder).mkdir()
    (tmp_path / folder / "a\x1bb").symlink_to(tmp_path / "none")
    assert pipeline.main(["--work", str(tmp_path)]) == 1
    assert seen == []
    err = capsys.readouterr().err
    assert err == f"pipeline failed: linked work path: {folder}/a\\x1bb\n"


@pytest.mark.parametrize("locked", [".", "logs", "target/inner"])
@pytest.mark.parametrize("mode", [0o000, 0o600])
def test_main_reports_a_permission_error(
    locked: str,
    mode: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if os.geteuid() == 0:
        pytest.skip("root ignores file modes")
    seen = capture(monkeypatch)
    work = tmp_path / "work\x1bname"
    folder = work / locked
    (folder / "below").mkdir(parents=True)
    folder.chmod(mode)
    try:
        code = pipeline.main(["--work", str(work)])
    finally:
        folder.chmod(0o700)
    assert code == 1
    assert seen == []
    err = capsys.readouterr().err
    assert err.startswith("pipeline failed: cannot use the work folder: ")
    assert "Permission denied" in err
    assert "x1bname" in err
    assert "\x1b" not in err


@pytest.mark.parametrize(
    "name",
    [
        "source",
        "source.owner",
        "pipeline.duckdb",
        "pipeline.duckdb.wal",
        "pipeline.duckdb.tmp",
        "pipeline.duckdb.wal.checkpoint",
        "pipeline.duckdb.wal.recovery",
        "target",
        "logs",
        "site",
    ],
)
def test_main_refuses_a_linked_output_path(
    name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = capture(monkeypatch)
    other = tmp_path / "other"
    other.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    (work / name).symlink_to(other / "target_of_link")
    assert pipeline.main(["--work", str(work)]) == 1
    assert seen == []
    err = capsys.readouterr().err
    assert err == f"pipeline failed: linked work path: {name}\n"
    assert list(other.iterdir()) == []


def test_main_refuses_a_work_path_that_is_a_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = capture(monkeypatch)
    path = tmp_path / "file\x1bname"
    path.write_text("mine", encoding="utf-8")
    assert pipeline.main(["--work", str(path)]) == 1
    assert seen == []
    err = capsys.readouterr().err
    assert err.startswith("pipeline failed: cannot use the work folder: ")
    assert "x1bname" in err
    assert "\x1b" not in err
    assert path.read_text(encoding="utf-8") == "mine"


def empty_tables(folder: Path) -> list[str]:
    names = []
    for path in sorted(folder.glob("*.csv")):
        if len(path.read_text(encoding="utf-8").splitlines()) < 2:
            names.append(path.stem)
    return names


@pytest.mark.parametrize("size", ["small", "medium", "large"])
def test_two_months_leave_no_table_empty(size: str, tmp_path: Path) -> None:
    pipeline.generate(Config(tmp_path, 2, size))
    assert len(list(tmp_path.glob("source/*.csv"))) == 11
    assert empty_tables(tmp_path / "source") == []


@pytest.mark.parametrize("size", ["small", "medium"])
def test_an_empty_table_fails_source_freshness(
    size: str, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    pipeline.generate(Config(tmp_path, 1, size))
    assert "ar_receipts" in empty_tables(tmp_path / "source")
    load_raw(tmp_path / "source", tmp_path / "pipeline.duckdb")
    args = ["--work", str(tmp_path), "--steps", "source-freshness"]
    assert pipeline.main(args) == 1
    assert "freshness of raw.ar_receipts" in capfd.readouterr().out


@pytest.mark.parametrize(
    "args,message",
    [
        (["--work", ""], "work folder must not be blank"),
        (["--work", "  "], "work folder must not be blank"),
        (["--months", "1"], "months must be from 2 to 60, got 1"),
        (["--months", "61"], "months must be from 2 to 60, got 61"),
        (["--months", "two"], "months must be a whole number, got 'two'"),
        (["--size", "huge"], "invalid choice: 'huge'"),
        (["--steps", "deploy"], "invalid choice: 'deploy'"),
        (["--steps"], "expected at least one argument"),
        (["--work", "~no-such-user-here/x"], "unknown user in path"),
    ],
)
def test_main_usage_errors_exit_two(
    args: list[str],
    message: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = capture(monkeypatch)
    with pytest.raises(SystemExit) as stop:
        pipeline.main(args)
    assert stop.value.code == 2
    assert message in capsys.readouterr().err
    assert seen == []


def test_script_returns_the_exit_code_of_a_failed_step(tmp_path: Path) -> None:
    script = str(ROOT / "scripts" / "run_pipeline.py")
    done = subprocess.run(
        [sys.executable, script, "--work", "w", "--steps", "load-raw"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 1
    assert "step load-raw: failed (exit 1)" in done.stdout
    assert "step load-raw: LoaderError: missing file schema.json" in done.stderr


def test_piped_output_keeps_timing_lines_and_child_output_in_order(
    tmp_path: Path,
) -> None:
    script = str(ROOT / "scripts" / "run_pipeline.py")
    command = [sys.executable, script, "--work", "w", "--months", "2"]
    command += ["--steps", "generate", "load-raw", "source-freshness"]
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
    done = subprocess.run(
        command,
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout
    marks = [
        "work folder: ",
        "Wrote ",
        "step generate: ok",
        "step load-raw: ok",
        "Running with dbt=",
        "step source-freshness: ok",
        "pipeline: ok",
    ]
    places = [done.stdout.index(mark) for mark in marks]
    assert places == sorted(places), done.stdout


def snapshot_keys(db: Path) -> set[tuple[str, datetime]]:
    con = duckdb.connect(str(db), read_only=True)
    sql = "select dbt_scd_id, dbt_valid_from from snap_vendor"
    rows = con.execute(sql).fetchall()
    con.close()
    return {(str(row[0]), row[1]) for row in rows}


def test_stale_data_stops_at_source_freshness(
    source: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    load_raw(source, tmp_path / "pipeline.duckdb", datetime(2000, 1, 1))
    args = ["--work", str(tmp_path), "--steps", "source-freshness", "build"]
    assert pipeline.main(args) == 1
    out = capfd.readouterr().out
    assert "step source-freshness: failed (exit 1)" in out
    assert "step build:" not in out
    assert not (tmp_path / "target" / "run_results.json").exists()


def counts(db: Path) -> tuple[int, int, int]:
    con = duckdb.connect(str(db), read_only=True)
    sql = "select (select count(*) from raw.journal_lines), "
    sql += "(select count(*) from fct_gl_line), "
    sql += "(select count(*) from snap_vendor)"
    row = con.execute(sql).fetchone()
    con.close()
    assert row is not None
    return int(row[0]), int(row[1]), int(row[2])


def test_full_run_end_to_end_and_again_in_the_same_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    assert pipeline.main(["--work", "run", "--months", "3"]) == 0
    out = capfd.readouterr().out
    timed = [line for line in out.splitlines() if line.startswith("step ")]
    assert [line.split()[1] for line in timed] == [f"{name}:" for name in ORDER]
    assert all(": ok in " in line for line in timed)
    assert "pipeline: ok, steps: 6, total " in out
    built = out.split("step source-freshness: ok")[1].split("step build: ok")[0]
    assert "snapshotted" in built
    assert " ERROR=0 " in built and "Done. PASS=" in built
    work = tmp_path / "run"
    made = ["logs", "pipeline.duckdb", "site", "source", "source.owner", "target"]
    assert sorted(p.name for p in work.iterdir()) == made
    assert (work / "site" / "index.html").is_file()
    assert (work / "site" / "dbt-docs" / "index.html").is_file()
    raw, fact, vendors = counts(work / "pipeline.duckdb")
    assert raw == fact > 0
    assert vendors > 0
    history = snapshot_keys(work / "pipeline.duckdb")
    assert len(history) == vendors

    assert pipeline.main(["--work", "run", "--months", "2"]) == 0
    smaller, fact_again, vendors_again = counts(work / "pipeline.duckdb")
    assert 0 < smaller == fact_again < raw
    assert vendors_again == vendors
    assert snapshot_keys(work / "pipeline.duckdb") == history
    assert sorted(p.name for p in tmp_path.iterdir()) == ["run"]
