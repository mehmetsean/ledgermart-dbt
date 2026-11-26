import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

import duckdb
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ledgermart_dbt.loader import PATH_RULE, LoaderError, load_raw
from ledgermart_dbt.pipeline import StepError
from ledgermart_dbt.slim_ci import (
    MAX_MANIFEST,
    SCHEMAS,
    StateError,
    check_state,
    folded,
    main,
    side_path,
    slim_command,
)

from .dbt_helpers import ROOT, copy_project

GOOD = {
    "metadata": {"dbt_schema_version": "https://schemas.getdbt.com/dbt/manifest/v12"},
    "nodes": {},
}


def copy_database(prod: dict[str, Path], folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    db = folder / prod["db"].name
    shutil.copyfile(prod["db"], db)
    return db


def changed_project(folder: Path, model: str) -> Path:
    project = copy_project(folder)
    shutil.copytree(ROOT / "snapshots", project / "snapshots")
    if model:
        path = next((project / "models").rglob(f"{model}.sql"))
        path.write_text(path.read_text("utf-8") + "\n-- changed\n", "utf-8")
    return project


def run_slim(state: Path, db: Path, out: Path, project: Path = ROOT) -> int:
    args = ["--state", str(state), "--db", str(db), "--out", str(out)]
    return main([*args, "--project", str(project)])


def ran(out: Path) -> dict[str, str]:
    path = out / "target" / "run_results.json"
    if not path.is_file():
        return {}
    results = json.loads(path.read_text("utf-8"))["results"]
    return {
        item["unique_id"]: item["status"]
        for item in results
        if not item["unique_id"].startswith("operation.")
    }


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def descendants(manifest: dict[str, Any], start: str) -> set[str]:
    nodes: dict[str, Any] = {}
    for kind in ("nodes", "unit_tests", "exposures"):
        nodes.update(manifest[kind])
    found = {start}
    grew = True
    while grew:
        grew = False
        for key, node in nodes.items():
            parents = set(node["depends_on"]["nodes"])
            if key not in found and parents & found:
                found.add(key)
                grew = True
    return found


def test_command_is_the_documented_one() -> None:
    assert slim_command(Path("prod")) == [
        "build",
        "--select",
        "state:modified+",
        "--defer",
        "--state",
        "prod",
        "--full-refresh",
    ]


@pytest.mark.parametrize("model", ["", "copy"])
def test_unchanged_project_selects_nothing(
    built: dict[str, Path],
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    model: str,
) -> None:
    project = changed_project(tmp_path / "project", "") if model else ROOT
    state = built["work"] / "target"
    before = (state / "manifest.json").read_bytes()
    db = copy_database(built, tmp_path / "ci")
    assert run_slim(state, db, tmp_path / "out", project) == 0
    assert ran(tmp_path / "out") == {}
    assert "Nothing to do" in capfd.readouterr().out
    assert (state / "manifest.json").read_bytes() == before


def test_changed_model_selects_it_and_its_children(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = changed_project(tmp_path / "project", "fct_ar_open_item")
    state = built["work"] / "target"
    before = (state / "manifest.json").read_bytes()
    db = copy_database(built, tmp_path / "ci")
    db_before = digest(db)
    assert run_slim(state, db, tmp_path / "out", project) == 0
    assert digest(db) == db_before
    assert (tmp_path / "out" / "database" / db.name).is_file()
    results = ran(tmp_path / "out")
    models = {key.split(".")[2] for key in results if key.startswith("model.")}
    assert models == {"fct_ar_open_item", "rpt_ar_aging"}
    tests = {key.split(".")[2] for key in results if key.startswith("test.")}
    assert "assert_ar_aging_ties_to_open_items" in tests
    assert "assert_ap_aging_ties_to_open_items" not in tests
    manifest = json.loads(before)
    expected = descendants(manifest, "model.ledgermart.fct_ar_open_item")
    assert set(results) == expected
    assert results.pop("exposure.ledgermart.finance_dashboard") == "no-op"
    assert set(results.values()) <= {"success", "pass"}
    assert (state / "manifest.json").read_bytes() == before


def test_changed_leaf_model_leaves_its_parent_alone(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = changed_project(tmp_path / "project", "rpt_ap_aging")
    db = copy_database(built, tmp_path / "ci")
    assert run_slim(built["work"] / "target", db, tmp_path / "out", project) == 0
    results = ran(tmp_path / "out")
    models = {key.split(".")[2] for key in results if key.startswith("model.")}
    assert models == {"rpt_ap_aging"}


def test_empty_database_fails(built: dict[str, Path], tmp_path: Path) -> None:
    project = changed_project(tmp_path / "project", "rpt_ap_aging")
    db = tmp_path / built["db"].name
    duckdb.connect(str(db)).close()
    code = run_slim(built["work"] / "target", db, tmp_path / "out", project)
    assert code == 1
    path = tmp_path / "out" / "target" / "run_results.json"
    results = json.loads(path.read_text("utf-8"))["results"]
    errors = [str(r["message"]) for r in results if r["status"] == "error"]
    assert errors
    assert all("because the relation doesn't exist" in text for text in errors)


def test_changed_input_data_selects_nothing(
    built: dict[str, Path], tmp_path: Path
) -> None:
    db = copy_database(built, tmp_path / "ci")
    con = duckdb.connect(str(db))
    con.execute("update raw.journal_lines set memo = 'changed input'")
    con.close()
    assert run_slim(built["work"] / "target", db, tmp_path / "out") == 0
    assert ran(tmp_path / "out") == {}


def test_changed_incremental_model_rewrites_old_periods(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = changed_project(tmp_path / "project", "")
    path = project / "models" / "marts" / "fct_gl_line.sql"
    text = path.read_text("utf-8")
    assert "lines.memo," in text
    new = "case when length(lines.line_id) > 2 then 'changed' "
    new += "else lines.memo end as memo,"
    path.write_text(text.replace("lines.memo,", new), "utf-8")
    db = copy_database(built, tmp_path / "ci")
    con = duckdb.connect(str(db))
    con.execute(
        "insert into fct_gl_line select * replace "
        "('later' as line_id, '2099-01' as period) from fct_gl_line limit 1"
    )
    con.close()
    old_rows = (
        "select count(*), count(*) filter (where memo = 'changed') from fct_gl_line "
        "where period = (select min(period) from fct_gl_line)"
    )
    con = duckdb.connect(str(db), read_only=True)
    before = con.execute(old_rows).fetchall()[0]
    con.close()
    assert before[0] > 0 and before[1] == 0
    db_before = digest(db)
    code = run_slim(built["work"] / "target", db, tmp_path / "out", project)
    copy = tmp_path / "out" / "database" / db.name
    con = duckdb.connect(str(copy), read_only=True)
    after = con.execute(old_rows).fetchall()[0]
    con.close()
    assert after == (before[0], before[0])
    assert code == 0
    assert digest(db) == db_before


@pytest.mark.parametrize(
    "path,old,new",
    [
        ("macros/generate_schema_name.sql", "| trim", "| trim | lower"),
        ("macros/dq_results.sql", "test_name varchar", "test_name text"),
        ("dbt_project.yml", "on-run-end:\n", 'on-run-end:\n  - "select 1"\n'),
        ("dbt_project.yml", "on-run-start:\n", 'on-run-start:\n  - "select 1"\n'),
    ],
)
def test_changes_outside_nodes_select_nothing(
    built: dict[str, Path], tmp_path: Path, path: str, old: str, new: str
) -> None:
    project = changed_project(tmp_path / "project", "")
    file = project / path
    text = file.read_text("utf-8")
    assert text.count(old) == 1
    file.write_text(text.replace(old, new), "utf-8")
    db = copy_database(built, tmp_path / "ci")
    assert run_slim(built["work"] / "target", db, tmp_path / "out", project) == 0
    assert ran(tmp_path / "out") == {}


def test_dbt_exit_code_is_passed_on(
    folders: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(command: list[str], env: dict[str, str]) -> None:
        raise StepError(2, "command failed")

    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", fail)
    code = run_slim(folders["state"], folders["db"], folders["out"])
    assert code == 2
    assert capsys.readouterr().err == "slim ci failed: command failed\n"


def test_ci_doc_matches_the_code() -> None:
    text = (ROOT / "docs" / "ci.md").read_text("utf-8")
    command = " ".join(slim_command(Path("<production artifacts>")))
    assert f"`dbt {command}`" in text
    assert f"at most {MAX_MANIFEST // 1_000_000} MB" in text


def test_copy_with_another_file_name_works(
    built: dict[str, Path], tmp_path: Path
) -> None:
    project = changed_project(tmp_path / "project", "int_ar_open_items")
    db = tmp_path / "renamed.duckdb"
    shutil.copyfile(built["db"], db)
    assert run_slim(built["work"] / "target", db, tmp_path / "out", project) == 0
    results = ran(tmp_path / "out")
    assert "model.ledgermart.int_ar_open_items" in results
    assert results.pop("exposure.ledgermart.finance_dashboard") == "no-op"
    assert set(results.values()) <= {"success", "pass"}


def make_state(folder: Path, data: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_bytes(data)
    return folder


def refused(
    capsys: pytest.CaptureFixture[str], state: Path, db: Path, out: Path
) -> str:
    assert run_slim(state, db, out) == 1
    return capsys.readouterr().err.strip()


@pytest.fixture
def folders(tmp_path: Path) -> dict[str, Path]:
    root = tmp_path.resolve()
    state = make_state(root / "state", json.dumps(GOOD).encode())
    db = root / "ci.duckdb"
    db.write_bytes(b"")
    return {"root": root, "state": state, "db": db, "out": root / "out"}


def test_missing_state_folder(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    state = folders["root"] / "nowhere"
    text = refused(capsys, state, folders["db"], folders["out"])
    assert text == f"slim ci failed: state folder not found: {state}"
    assert not folders["out"].exists()


def test_state_that_is_a_file(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    text = refused(capsys, folders["db"], folders["db"], folders["out"])
    assert text == f"slim ci failed: state folder is not a folder: {folders['db']}"


def test_linked_state_folder(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    link = folders["root"] / "link"
    link.symlink_to(folders["state"])
    text = refused(capsys, link, folders["db"], folders["out"])
    assert text == f"slim ci failed: state folder is a link: {link}"


@pytest.mark.parametrize("flag", ["state", "db"])
@pytest.mark.parametrize("spelling", ["{}", "{}/.", "zz/../{}", "./zz/../{}"])
def test_input_that_names_a_link_is_refused(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    flag: str,
    spelling: str,
) -> None:
    root = folders["root"]
    (root / "link").symlink_to(folders[flag])
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    monkeypatch.chdir(root)
    given = Path(spelling.format("link"))
    paths = {"state": folders["state"], "db": folders["db"], flag: given}
    before = everything(root)
    text = refused(capsys, paths["state"], paths["db"], folders["out"])
    reason = {
        "state": "state folder is a link",
        "db": "database is not a regular file",
    }[flag]
    assert text == f"slim ci failed: {reason}: {given}"
    assert everything(root) == before


def test_state_without_manifest(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    (folders["state"] / "manifest.json").unlink()
    text = refused(capsys, folders["state"], folders["db"], folders["out"])
    assert text == (
        f"slim ci failed: no manifest.json in state folder: {folders['state']}"
    )


@pytest.mark.parametrize("kind", ["link", "folder", "pipe"])
def test_manifest_must_be_a_regular_file(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    path = folders["state"] / "manifest.json"
    path.rename(folders["root"] / "real.json")
    if kind == "link":
        path.symlink_to(folders["root"] / "real.json")
    elif kind == "folder":
        path.mkdir()
    else:
        os.mkfifo(path)
    text = refused(capsys, folders["state"], folders["db"], folders["out"])
    assert text == f"slim ci failed: manifest.json is not a regular file: {path}"


def test_manifest_swapped_after_the_first_check(
    folders: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = folders["state"] / "manifest.json"
    regular = os.lstat(path)
    path.unlink()
    os.mkfifo(path)
    monkeypatch.setattr(os, "lstat", lambda *args, **kwargs: regular)
    with pytest.raises(
        StateError, match=re.escape(f"manifest.json is not a regular file: {path}")
    ):
        check_state(folders["state"])


@pytest.mark.parametrize(
    "data,reason",
    [
        (b"", "is not valid JSON"),
        (b"{", "is not valid JSON"),
        (b"\xff\xfe\x00", "is not valid JSON"),
        (b"[" * 100000, "is not valid JSON"),
        (b"[]", "is not a dbt manifest"),
        (b"{}", "is not a dbt manifest"),
        (b'{"metadata": [], "nodes": {}}', "is not a dbt manifest"),
        (b'{"metadata": {}, "nodes": {}}', "is not a dbt manifest"),
        (
            b'{"metadata": {"dbt_schema_version": 12}, "nodes": {}}',
            "is not a dbt manifest",
        ),
        (
            b'{"metadata": {"dbt_schema_version": "x/dbt/catalog/v1"}, "nodes": {}}',
            "is not a dbt manifest",
        ),
        (
            b'{"metadata": {"dbt_schema_version": "x/dbt/manifest/v12"}, "nodes": []}',
            "is not a dbt manifest",
        ),
    ],
)
def test_bad_manifest(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    data: bytes,
    reason: str,
) -> None:
    make_state(folders["state"], data)
    path = folders["state"] / "manifest.json"
    text = refused(capsys, folders["state"], folders["db"], folders["out"])
    assert text == f"slim ci failed: manifest.json {reason}: {path}"
    assert not folders["out"].exists()


@pytest.mark.parametrize("extra,ok", [(0, True), (1, False)])
def test_manifest_size_limit(
    folders: dict[str, Path], monkeypatch: pytest.MonkeyPatch, extra: int, ok: bool
) -> None:
    monkeypatch.setattr("ledgermart_dbt.slim_ci.MAX_MANIFEST", 1000)
    data = json.dumps(GOOD).encode()
    make_state(folders["state"], data.ljust(1000 + extra))
    if ok:
        check_state(folders["state"])
    else:
        with pytest.raises(StateError, match=re.escape("manifest.json is too large: ")):
            check_state(folders["state"])


@settings(max_examples=60, deadline=None)
@given(data=st.one_of(st.binary(), st.text().map(str.encode)))
def test_any_manifest_gives_a_clean_error(
    tmp_path_factory: pytest.TempPathFactory, data: bytes
) -> None:
    state = make_state(tmp_path_factory.mktemp("random"), data)
    with pytest.raises(StateError, match=re.escape("manifest.json is not ")):
        check_state(state)


def test_missing_database(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    db = folders["root"] / "none.duckdb"
    text = refused(capsys, folders["state"], db, folders["out"])
    assert text == f"slim ci failed: database is not a regular file: {db}"


@pytest.mark.parametrize(
    "name",
    [
        *(f"{s}.duckdb" for s in (*SCHEMAS, "system", "temp")),
        "DQ_FAILURES.db",
        "raw",
        "raw.prod.duckdb",
        ".main.duckdb",
        "dq_failures.v2.duckdb",
    ],
)
def test_database_named_like_a_schema(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    db = folders["root"] / name
    db.write_bytes(b"")
    text = refused(capsys, folders["state"], db, folders["out"])
    assert text == f"slim ci failed: database name is taken by dbt or DuckDB: {db}"
    assert not folders["out"].exists()


def test_schema_names_are_the_project_schemas(built: dict[str, Path]) -> None:
    con = duckdb.connect(str(built["db"]), read_only=True)
    rows = con.execute(
        "select distinct schema_name from information_schema.schemata "
        "where catalog_name = current_database()"
    ).fetchall()
    con.close()
    assert sorted(row[0] for row in rows) == sorted(SCHEMAS)


@pytest.mark.parametrize("end", [".wal", ".wal.checkpoint", ".wal.recovery"])
@pytest.mark.parametrize("kind", ["file", "folder"])
def test_database_with_a_wal_file(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    end: str,
) -> None:
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    wal = folders["db"].with_name(folders["db"].name + end)
    if kind == "file":
        wal.write_bytes(b"x")
    else:
        wal.mkdir()
    text = refused(capsys, folders["state"], folders["db"], folders["out"])
    message = f"database has a {end} file, close it cleanly first: {folders['db']}"
    assert text == f"slim ci failed: {message}"
    assert not folders["out"].exists()


def test_linked_database(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    link = folders["root"] / "link.duckdb"
    link.symlink_to(folders["db"])
    text = refused(capsys, folders["state"], link, folders["out"])
    assert text == f"slim ci failed: database is not a regular file: {link}"


def test_output_folder_with_content_is_left_alone(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    folders["out"].mkdir()
    (folders["out"] / "keep.txt").write_text("keep", "utf-8")
    text = refused(capsys, folders["state"], folders["db"], folders["out"])
    assert text == f"slim ci failed: output folder is not empty: {folders['out']}"
    assert [p.name for p in folders["out"].iterdir()] == ["keep.txt"]


@pytest.mark.parametrize("kind", ["file", "link"])
def test_output_that_is_not_a_folder(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    if kind == "file":
        folders["out"].write_text("x", "utf-8")
    else:
        folders["out"].symlink_to(folders["root"] / "elsewhere")
    text = refused(capsys, folders["state"], folders["db"], folders["out"])
    assert text == f"slim ci failed: output is not a folder: {folders['out']}"


@pytest.mark.parametrize("name", ["", "inner", "a/b"])
def test_output_inside_the_state_folder(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str], name: str
) -> None:
    out = folders["state"] / name if name else folders["state"]
    text = refused(capsys, folders["state"], folders["db"], out)
    assert text == f"slim ci failed: output folder is in the state folder: {out}"
    assert [p.name for p in folders["state"].iterdir()] == ["manifest.json"]


def everything(root: Path) -> list[str]:
    return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


def no_run(command: list[str], env: dict[str, str]) -> None:
    raise AssertionError("dbt must not start")


@pytest.mark.parametrize(
    "start,out,reason",
    [
        (".", "prod/target/../zz/..", "output folder is not empty"),
        (".", "prod/zz/..", "output folder is not empty"),
        (".", "zz/..", "output folder is not empty"),
        (".", "prod/target/zz/..", "output folder is in the state folder"),
        (".", "x/../prod/target/new", "output folder is in the state folder"),
        (".", "link", "output is not a folder"),
        (".", "link/new", "output folder is in the state folder"),
        (".", "link/..", "output folder is in the state folder"),
        ("prod/target", "new", "output folder is in the state folder"),
        ("prod/target", ".", "output folder is in the state folder"),
        ("prod/target/sub", "..", "output folder is in the state folder"),
    ],
)
def test_roundabout_output_paths_write_nothing(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    start: str,
    out: str,
    reason: str,
) -> None:
    root = folders["root"]
    state = make_state(root / "prod" / "target", json.dumps(GOOD).encode())
    (state / "sub").mkdir()
    (root / "link").symlink_to(state / "sub")
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    monkeypatch.chdir(root / start)
    before = everything(root)
    manifest = (state / "manifest.json").read_bytes()
    text = refused(capsys, state, folders["db"], Path(out))
    assert text == f"slim ci failed: {reason}: {Path(out)}"
    assert everything(root) == before
    assert (state / "manifest.json").read_bytes() == manifest


@pytest.mark.parametrize("out", ["link", "zz/../link", "./zz/../link"])
def test_output_that_names_a_link_is_refused(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    out: str,
) -> None:
    root = folders["root"]
    (root / "real").mkdir()
    (root / "link").symlink_to(root / "real")
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    monkeypatch.chdir(root)
    before = everything(root)
    text = refused(capsys, folders["state"], folders["db"], Path(out))
    assert text == f"slim ci failed: output is not a folder: {Path(out)}"
    assert everything(root) == before


def test_resolved_output_is_what_dbt_gets(
    folders: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, str] = {}

    def keep(command: list[str], env: dict[str, str]) -> None:
        seen.update(env)

    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", keep)
    root = folders["root"]
    out = root / "missing" / ".." / "new"
    assert run_slim(folders["state"], folders["db"], out) == 0
    assert seen["DBT_TARGET_PATH"] == str(root / "new" / "target")
    assert seen["DBT_LOG_PATH"] == str(root / "new" / "logs")
    assert seen["DBT_SEND_ANONYMOUS_USAGE_STATS"] == "false"
    assert seen["LEDGERMART_DB"] == str(root / "new" / "database" / "ci.duckdb")
    assert (root / "new" / "database" / "ci.duckdb").is_file()
    assert (root / "new").is_dir()
    assert not (root / "missing").exists()


def other_spelling(root: Path, kind: str) -> Path:
    if kind == "case":
        if not (root / "STATE").exists():
            pytest.skip("file names are case sensitive here")
        return root / "STATE"
    (root / "alias").symlink_to(root, target_is_directory=True)
    return root / "alias" / "state"


@pytest.mark.parametrize("kind", ["case", "linked parent"])
def test_output_in_state_under_another_spelling(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    spelled = other_spelling(folders["root"], kind)
    if kind == "case":
        state, out = folders["state"], spelled / "new"
    else:
        state, out = spelled, folders["state"] / "new"
    text = refused(capsys, state, folders["db"], out)
    assert text == f"slim ci failed: output folder is in the state folder: {out}"
    assert [p.name for p in folders["state"].iterdir()] == ["manifest.json"]


@pytest.mark.parametrize("kind", ["plain", "case", "linked parent"])
def test_database_inside_the_state_folder(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    real = folders["state"] / "ci.duckdb"
    real.write_bytes(b"")
    state, db = folders["state"], real
    if kind == "case":
        db = other_spelling(folders["root"], kind) / "ci.duckdb"
    elif kind == "linked parent":
        state = other_spelling(folders["root"], kind)
    text = refused(capsys, state, db, folders["out"])
    assert text == f"slim ci failed: database is inside the state folder: {db}"
    assert not folders["out"].exists()


def link_side_file(root: Path, db: Path, kind: str) -> Path:
    victim = root / "victim"
    victim.write_text("keep", "utf-8")
    if kind == "inside":
        folder = db.with_name(db.name + ".tmp")
        folder.mkdir()
        side = folder / "part"
    else:
        side = db.with_name(db.name + kind)
    side.symlink_to(victim)
    return side


@pytest.mark.parametrize(
    "kind", [".wal", ".tmp", ".wal.checkpoint", ".wal.recovery", "inside"]
)
def test_linked_database_side_file(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    side = link_side_file(folders["root"], folders["db"], kind)
    text = refused(capsys, folders["state"], folders["db"], folders["out"])
    assert text == f"slim ci failed: linked database side file: {side}"
    assert not folders["out"].exists()


@pytest.mark.parametrize(
    "kind", [".wal", ".tmp", ".wal.checkpoint", ".wal.recovery", "inside"]
)
def test_loader_refuses_a_linked_side_file(tmp_path: Path, kind: str) -> None:
    root = tmp_path.resolve()
    db = root / "load.duckdb"
    side = link_side_file(root, db, kind)
    message = f"linked database side file: {ascii(str(side))}"
    with pytest.raises(LoaderError, match=re.escape(message)):
        load_raw(root, db)
    assert not db.exists()
    assert (root / "victim").read_text("utf-8") == "keep"


def test_dbt_that_cannot_start(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = folders["root"] / "no-dbt"
    monkeypatch.setattr("ledgermart_dbt.slim_ci.DBT", missing)
    text = refused(capsys, folders["state"], folders["db"], folders["out"])
    assert text.startswith("slim ci failed: could not start dbt: ")
    assert str(missing) in text


def test_project_without_dbt_file(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = folders["root"]
    code = run_slim(folders["state"], folders["db"], folders["out"], root)
    assert code == 1
    text = capsys.readouterr().err.strip()
    assert text == f"slim ci failed: no dbt_project.yml in project folder: {root}"


@pytest.mark.parametrize("mark", ["*", "?", "[", "]", "#", "\\"])
@pytest.mark.parametrize("flag", ["--state", "--db", "--out", "--project"])
def test_pattern_characters_are_refused(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    flag: str,
    mark: str,
) -> None:
    values = {
        "--state": folders["state"],
        "--db": folders["db"],
        "--out": folders["out"],
        "--project": ROOT,
    }
    values[flag] = folders["root"] / f"bad{mark}name"
    args = [part for key, value in values.items() for part in (key, str(value))]
    assert main(args) == 1
    err = capsys.readouterr().err
    name = {"--db": "database", "--out": "output"}.get(flag, flag[2:])
    assert err.startswith(f"slim ci failed: {name} {PATH_RULE}: ")


def test_hostile_path_is_escaped_and_cut(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    state = folders["root"] / ("a\x1b‮" + "/b" * 400)
    text = refused(capsys, state, folders["db"], folders["out"])
    assert "\x1b" not in text and "‮" not in text
    assert "a\\x1b\\u202e" in text
    assert text.endswith(" (cut)")


def test_long_name_gives_a_clean_error(
    folders: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    state = folders["root"] / ("n" * 5000)
    text = refused(capsys, state, folders["db"], folders["out"])
    assert text.startswith(
        ("slim ci failed: cannot use a path: ", "slim ci failed: state folder not")
    )


@pytest.mark.parametrize(
    "args,message",
    [
        (["--state", " "], "argument --state: path must not be blank"),
        (
            ["--state", "~no_such_user_here/x"],
            "unknown user in path: '~no_such_user_here/x'",
        ),
        (["--extra\x1b"], "unrecognized arguments: --extra\\x1b"),
        ([], "the following arguments are required: --state, --db, --out"),
    ],
)
def test_wrong_arguments(
    capsys: pytest.CaptureFixture[str], args: list[str], message: str
) -> None:
    full = args
    if args[:1] == ["--extra\x1b"]:
        full = ["--state", "s", "--db", "d", "--out", "o", *args]
    with pytest.raises(SystemExit) as stop:
        main(full)
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert message in err
    assert "\x1b" not in err


@pytest.mark.parametrize("end", [".wal", ".WAL.checkpoint", ".tmp", ".wal/run"])
def test_out_on_a_database_side_path(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    end: str,
) -> None:
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    db = folders["db"]
    out = db.parent / (db.name + end)
    text = refused(capsys, folders["state"], db, out)
    assert text == f"slim ci failed: output folder is a database side file path: {out}"
    assert not out.exists()


@pytest.mark.parametrize("alias", ["link", "accent"])
def test_out_on_a_side_path_spelled_another_way(
    folders: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    alias: str,
) -> None:
    monkeypatch.setattr("ledgermart_dbt.slim_ci.run", no_run)
    db = folders["db"]
    out = db.parent / (db.name + ".wal")
    if alias == "link":
        link = folders["root"] / "alias"
        link.symlink_to(db.parent, target_is_directory=True)
        out = link / out.name
    else:
        db = db.rename(db.parent / "pipeline.d\u00e9")
        out = db.parent / "pipeline.de\u0301.wal"
    text = refused(capsys, folders["state"], db, out)
    assert "output folder is a database side file path" in text
    assert not out.exists()


@pytest.mark.parametrize("same", [True, False])
def test_side_path_compares_folders_not_text(tmp_path: Path, same: bool) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "alias").symlink_to(tmp_path / "a", target_is_directory=True)
    folder = "alias" if same else "b"
    out = tmp_path / folder / "x.duckdb.wal" / "run"
    assert side_path(out, tmp_path / "a" / "x.duckdb") is same


@pytest.mark.parametrize(
    "left,right",
    [
        ("\u1fb4", "\u1fb3\u0301"),
        ("D\u00c9.WAL", "de\u0301.wal"),
    ],
)
def test_folded_matches_other_spellings(left: str, right: str) -> None:
    assert folded(left) == folded(right)
