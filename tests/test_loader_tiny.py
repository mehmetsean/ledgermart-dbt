import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ledgermart_dbt.loader import LoaderError, load_raw, main
from tests import tiny


def make(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "src"
    tiny.write_tiny(source)
    return source, tmp_path / "out.duckdb"


def query(db: Path, sql: str) -> list[tuple[object, ...]]:
    con = duckdb.connect(str(db), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_row_counts_and_sums(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    counts = load_raw(source, db)
    assert counts == tiny.ROWS
    assert query(db, "select count(*) from raw.accounts") == [(3,)]
    assert query(db, "select count(*) from raw.lines") == [(4,)]
    sums = query(db, "select sum(debit_cents), sum(credit_cents) from raw.lines")
    assert sums == [(12550, 12550)]


def test_money_is_integer_cents(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    load_raw(source, db)
    types = {
        name: kind
        for name, kind in query(
            db,
            "select column_name, data_type from "
            "information_schema.columns where table_name = 'lines'",
        )
    }
    assert types["debit_cents"] == "BIGINT"
    assert types["credit_cents"] == "BIGINT"
    assert types["posted"] == "DATE"
    assert query(db, "select debit_cents from raw.lines where line_id = 'L1'") == [
        (10050,)
    ]


def test_loader_columns(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    when = datetime(2026, 1, 2, 3, 4, 5)
    load_raw(source, db, loaded_at=when)
    rows = query(db, "select distinct _loaded_at, _source_sha256 from raw.accounts")
    assert rows == [(when, tiny.sha(tiny.ACCOUNTS))]
    rows = query(db, "select distinct _source_sha256 from raw.lines")
    assert rows == [(tiny.sha(tiny.LINES),)]
    types = {
        name: kind
        for name, kind in query(
            db,
            "select column_name, data_type from "
            "information_schema.columns where table_name = 'lines'",
        )
    }
    assert types["_loaded_at"] == "TIMESTAMP"


def test_empty_cell_is_null(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    load_raw(source, db)
    assert query(db, "select count(*) from raw.lines where memo is null") == [(2,)]


def test_reload_replaces_rows(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    load_raw(source, db)
    load_raw(source, db)
    assert query(db, "select count(*) from raw.lines") == [(4,)]


def test_hash_mismatch_fails_and_writes_nothing(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "lines.csv").write_text(
        tiny.LINES + "L5,2025-02-01,1000,1,0,\n", encoding="utf-8"
    )
    with pytest.raises(LoaderError, match=re.escape("sha256 mismatch for lines.csv")):
        load_raw(source, db)
    assert not db.exists()


def test_missing_manifest_entry_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    del manifest["files"]["accounts.csv"]
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("accounts.csv is not in the manifest")
    ):
        load_raw(source, db)


def test_missing_csv_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "accounts.csv").unlink()
    with pytest.raises(LoaderError, match=re.escape("missing file accounts.csv")):
        load_raw(source, db)


def test_header_mismatch_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    bad = tiny.ACCOUNTS.replace("account_name", "name")
    (source / "accounts.csv").write_text(bad, encoding="utf-8")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["accounts.csv"] = tiny.sha(bad)
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(
        LoaderError,
        match=re.escape("header of accounts.csv does not match schema.json"),
    ):
        load_raw(source, db)


def test_fractional_cents_fail(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    bad = tiny.LINES.replace("10050", "100.50")
    (source / "lines.csv").write_text(bad, encoding="utf-8")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["lines.csv"] = tiny.sha(bad)
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(
        LoaderError,
        match=re.escape(
            "could not load lines: Invalid Input Error: "
            "not an integer in lines.debit_cents"
        ),
    ):
        load_raw(source, db)
    assert query(
        db, "select count(*) from information_schema.tables where table_schema = 'raw'"
    ) == [(0,)]


def test_bad_identifier_in_schema_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines; drop table x"] = schema["tables"].pop("lines")
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("bad name in schema: 'lines; drop table x'")
    ):
        load_raw(source, db)


def test_unknown_type_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines"]["columns"][1]["type"] = "float"
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("unsupported type float in lines")):
        load_raw(source, db)


def test_empty_integer_cell_is_null(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    text = tiny.LINES.replace("L3,2025-01-31,6000,2500", "L3,2025-01-31,6000,")
    (source / "lines.csv").write_text(text, encoding="utf-8")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["lines.csv"] = tiny.sha(text)
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    load_raw(source, db)
    assert query(db, "select count(*) from raw.lines where debit_cents is null") == [
        (1,)
    ]


def test_missing_schema_file_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "schema.json").unlink()
    with pytest.raises(LoaderError, match=re.escape("missing file schema.json")):
        load_raw(source, db)


def test_main_prints_counts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source, db = make(tmp_path)
    assert main([str(source), str(db)]) == 0
    out = capsys.readouterr().out
    assert "raw.accounts: 3 rows" in out
    assert "raw.lines: 4 rows" in out


def test_main_reports_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source, db = make(tmp_path)
    (source / "lines.csv").write_text("tampered\n", encoding="utf-8")
    assert main([str(source), str(db)]) == 1
    assert "load failed: sha256 mismatch for lines.csv" in capsys.readouterr().out


def test_invalid_json_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "schema.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("schema.json is not valid JSON")):
        load_raw(source, db)


def test_schema_without_tables_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "schema.json").write_text("{}", encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("schema.json has no tables")):
        load_raw(source, db)


def set_lines(source: Path, text: str) -> None:
    (source / "lines.csv").write_text(text, encoding="utf-8")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["lines.csv"] = tiny.sha(text)
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


HEAD = "line_id,posted,account_id,debit_cents,credit_cents,memo\n"


def test_schema_as_list_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "schema.json").write_text("[]", encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("schema.json must hold a JSON object")
    ):
        load_raw(source, db)


def test_manifest_without_files_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("manifest.json has no files")):
        load_raw(source, db)


def test_failed_reload_keeps_old_rows(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    load_raw(source, db)
    set_lines(source, HEAD + "L9,2025-01-01,1000,1.5,0,x\n")
    with pytest.raises(
        LoaderError, match=re.escape("not an integer in lines.debit_cents")
    ):
        load_raw(source, db)
    assert query(db, "select sum(debit_cents) from raw.lines") == [(12550,)]
    assert query(db, "select count(*) from raw.accounts") == [(3,)]


def test_negative_integer_is_accepted(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, HEAD + "L9,2025-01-01,1000,-5,0,x\n")
    load_raw(source, db)
    assert query(db, "select debit_cents from raw.lines") == [(-5,)]


@pytest.mark.parametrize("bad", ["+5", " 5"])
def test_bad_integer_fails(tmp_path: Path, bad: str) -> None:
    source, db = make(tmp_path)
    set_lines(source, HEAD + f"L9,2025-01-01,1000,{bad},0,x\n")
    with pytest.raises(
        LoaderError, match=re.escape("not an integer in lines.debit_cents")
    ):
        load_raw(source, db)


def test_overflow_integer_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, HEAD + "L9,2025-01-01,1000,99999999999999999999,0,x\n")
    with pytest.raises(
        LoaderError,
        match=re.escape(
            "could not load lines: Conversion Error: "
            "Could not convert string '99999999999999999999' to INT64"
        ),
    ):
        load_raw(source, db)


def test_invalid_date_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, HEAD + "L9,2025-13-45,1000,1,0,x\n")
    with pytest.raises(
        LoaderError,
        match=re.escape(
            "could not load lines: Conversion Error: date field value out of range"
        ),
    ):
        load_raw(source, db)


def test_header_only_file_loads_zero_rows(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, HEAD)
    assert load_raw(source, db)["lines"] == 0


def test_duplicate_ids_load_as_is(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    row = "L9,2025-01-01,1000,1,0,x\n"
    set_lines(source, HEAD + row + row)
    assert load_raw(source, db)["lines"] == 2


def test_short_row_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, HEAD + "L9,2025-01-01\n")
    with pytest.raises(
        LoaderError, match=re.escape("row 2 of lines.csv has 2 field(s), expected 6")
    ):
        load_raw(source, db)


def test_real_synthbiz_output_loads(tmp_path: Path) -> None:
    out = tmp_path / "data"
    run = [sys.executable, "-P", "-m", "synthbiz", "generate", "--seed", "7"]
    run += ["--months", "3", "--size", "small", "--out", str(out)]
    subprocess.run(run, check=True, capture_output=True)
    counts = load_raw(out, tmp_path / "real.duckdb")
    schema = json.loads((out / "schema.json").read_text(encoding="utf-8"))
    assert set(counts) == set(schema["tables"])
    assert all(rows > 0 for table, rows in counts.items())


def test_table_without_columns_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    del schema["tables"]["lines"]["columns"]
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("table lines must have a list of columns")
    ):
        load_raw(source, db)


def test_invalid_manifest_json_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "manifest.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("manifest.json is not valid JSON")):
        load_raw(source, db)


def test_manifest_as_list_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "manifest.json").write_text("[]", encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("manifest.json must hold a JSON object")
    ):
        load_raw(source, db)


def test_column_without_type_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    del schema["tables"]["lines"]["columns"][1]["type"]
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("schema.json is missing 'type'")):
        load_raw(source, db)


def test_duplicate_column_names_fail(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines"]["columns"][1]["name"] = "line_id"
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("duplicate column name in lines")):
        load_raw(source, db)


def test_empty_column_list_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines"]["columns"] = []
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("no columns for lines")):
        load_raw(source, db)


def test_aware_loaded_at_is_converted_to_utc(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    zone = timezone(timedelta(hours=-8))
    load_raw(source, db, loaded_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=zone))
    when = datetime(2026, 1, 2, 11, 4, 5, tzinfo=UTC).replace(tzinfo=None)
    assert query(db, "select distinct _loaded_at from raw.accounts") == [(when,)]


def test_non_utf8_schema_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "schema.json").write_bytes(b"\xff\xfe{")
    with pytest.raises(LoaderError, match=re.escape("schema.json is not valid JSON")):
        load_raw(source, db)


def test_non_utf8_csv_header_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "lines.csv").write_bytes(b"\xff\xfe")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["lines.csv"] = tiny.sha_bytes(b"\xff\xfe")
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("lines.csv is not valid UTF-8")):
        load_raw(source, db)


def test_bom_header_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, "\ufeff" + HEAD)
    with pytest.raises(
        LoaderError, match=re.escape("header of lines.csv does not match schema.json")
    ):
        load_raw(source, db)


def test_column_without_name_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    del schema["tables"]["lines"]["columns"][1]["name"]
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("column name in lines must be a string")
    ):
        load_raw(source, db)


def test_long_row_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, HEAD + "L9,2025-01-01,1000,1,0,x,extra\n")
    with pytest.raises(
        LoaderError, match=re.escape("row 2 of lines.csv has 7 field(s), expected 6")
    ):
        load_raw(source, db)


def test_missing_manifest_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "manifest.json").unlink()
    with pytest.raises(LoaderError, match=re.escape("missing file manifest.json")):
        load_raw(source, db)


def test_uppercase_column_name_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines"]["columns"][1]["name"] = "Posted"
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("bad name in schema: 'Posted'")):
        load_raw(source, db)


def test_zero_byte_csv_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, "")
    with pytest.raises(
        LoaderError, match=re.escape("header of lines.csv does not match schema.json")
    ):
        load_raw(source, db)


def test_tables_as_list_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "schema.json").write_text('{"tables": []}', encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("schema.json has no tables")):
        load_raw(source, db)


def test_columns_as_strings_fail(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines"]["columns"] = ["x"]
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("column in lines must be a JSON object")
    ):
        load_raw(source, db)


def test_non_utf8_data_row_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    data = HEAD.encode("utf-8") + b"L9,2025-01-01,1000,1,0,\xff\n"
    (source / "lines.csv").write_bytes(data)
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["lines.csv"] = tiny.sha_bytes(data)
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("lines.csv is not valid UTF-8")):
        load_raw(source, db)


def test_table_spec_as_list_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines"] = []
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("table lines must have a list of columns")
    ):
        load_raw(source, db)


def test_non_string_column_name_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines"]["columns"][1]["name"] = 5
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(
        LoaderError, match=re.escape("column name in lines must be a string")
    ):
        load_raw(source, db)


def test_huge_field_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    set_lines(source, HEAD + "L9,2025-01-01,1000,1,0," + "x" * 200000 + "\n")
    with pytest.raises(
        LoaderError,
        match=re.escape("lines.csv is not valid CSV: field larger than field limit"),
    ):
        load_raw(source, db)


@settings(max_examples=40, deadline=None)
@given(st.integers(min_value=-(2**63), max_value=2**63 - 1))
def test_any_int64_loads_unchanged(
    tmp_path_factory: pytest.TempPathFactory, value: int
) -> None:
    base = tmp_path_factory.mktemp("prop")
    source, db = make(base)
    set_lines(source, HEAD + f"L9,2025-01-01,1000,{value},0,x\n")
    load_raw(source, db)
    assert query(db, "select debit_cents from raw.lines") == [(value,)]


@settings(max_examples=40, deadline=None)
@given(
    st.text(alphabet="abc+ .e-", min_size=1, max_size=6).filter(
        lambda t: not re.fullmatch(r"-?[0-9]+", t) and "," not in t
    )
)
def test_non_integer_text_is_rejected(
    tmp_path_factory: pytest.TempPathFactory, text: str
) -> None:
    base = tmp_path_factory.mktemp("prop")
    source, db = make(base)
    set_lines(source, HEAD + f'L9,2025-01-01,1000,"{text}",0,x\n')
    with pytest.raises(
        LoaderError, match=re.escape("not an integer in lines.debit_cents")
    ):
        load_raw(source, db)


def test_list_type_fails(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    schema = json.loads((source / "schema.json").read_text(encoding="utf-8"))
    schema["tables"]["lines"]["columns"][1]["type"] = []
    (source / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("unsupported type [] in lines")):
        load_raw(source, db)


def test_empty_tables_fail(tmp_path: Path) -> None:
    source, db = make(tmp_path)
    (source / "schema.json").write_text('{"tables": {}}', encoding="utf-8")
    with pytest.raises(LoaderError, match=re.escape("schema.json has no tables")):
        load_raw(source, db)


def test_db_path_is_directory_fails(tmp_path: Path) -> None:
    source, _ = make(tmp_path)
    folder = tmp_path / "folder"
    folder.mkdir()
    with pytest.raises(LoaderError, match=re.escape("could not open database: ")):
        load_raw(source, folder)


@pytest.mark.parametrize("char", ["*", "?", "[", "]", "#", "\\"])
@pytest.mark.parametrize("place", ["source", "parent", "database"])
def test_special_characters_in_a_path_fail(
    char: str, place: str, tmp_path: Path
) -> None:
    source, db = make(tmp_path)
    odd = tmp_path / f"a{char}b\x1b"
    if place == "database":
        db = odd / "out.duckdb"
    else:
        source = odd / "src" if place == "parent" else odd
        tiny.write_tiny(source)
    message = "path must not contain * ? [ ] # or a backslash: "
    with pytest.raises(LoaderError, match=re.escape(message)) as stop:
        load_raw(source, db)
    assert "\x1b" not in str(stop.value)
    assert not db.exists()


def test_a_relative_path_under_a_special_folder_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    odd = tmp_path / "a[b"
    tiny.write_tiny(odd / "src")
    monkeypatch.chdir(odd)
    with pytest.raises(LoaderError, match="^path must not contain "):
        load_raw(Path("src"), Path("out.duckdb"))
    assert not (odd / "out.duckdb").exists()


@pytest.mark.parametrize("folder", ["account_id=zz", "memo=zz"])
def test_a_folder_name_with_an_equals_sign_adds_no_data(
    folder: str, tmp_path: Path
) -> None:
    source = tmp_path / folder
    tiny.write_tiny(source)
    db = tmp_path / "out.duckdb"
    load_raw(source, db)
    rows = query(db, "select account_id from raw.accounts order by account_id")
    assert rows == [("1000",), ("4000",), ("6000",)]
    assert query(db, "select count(*) from raw.lines where memo is null") == [(2,)]


def test_a_literal_tilde_folder_does_not_read_the_home_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    tiny.write_tiny(home / "src", tiny.LINES.replace("Sale", "Other"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(tmp_path)
    tiny.write_tiny(tmp_path / "~" / "src")
    load_raw(Path("~/src"), Path("~/out.duckdb"))
    db = tmp_path / "~" / "out.duckdb"
    assert query(db, "select count(*) from raw.lines where memo = 'Sale'") == [(1,)]
    assert not (home / "out.duckdb").exists()
