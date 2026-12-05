import re
import shutil
from collections.abc import Callable
from pathlib import Path

import duckdb
import pytest

from ledgermart_dbt import site
from ledgermart_dbt.site import SiteError, as_int, collect, one, write_site

from .test_site import dummy_docs, tiny_db

FILES = ["index.html", "walkthrough.html", "limits.html", "style.css"]


def edit(db: Path, sql: str) -> None:
    con = duckdb.connect(str(db))
    con.execute(sql)
    con.close()


def test_one_without_a_row_is_an_error() -> None:
    con = duckdb.connect(":memory:")
    with pytest.raises(
        SiteError, match=re.escape("query returned no row: select 1 where false")
    ):
        one(con, "select 1 where false")
    con.close()


@pytest.mark.parametrize("value", ["12", None, 1.5, True])
def test_as_int_refuses_other_types(value: object) -> None:
    with pytest.raises(
        SiteError, match=re.escape(f"expected a whole number, got {value!r}")
    ):
        as_int(value)


def test_as_int_accepts_negative_and_zero() -> None:
    assert as_int(-5) == -5
    assert as_int(0) == 0


def test_empty_cash_table_is_a_clean_error(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    edit(db, "delete from fct_cash_bridge_monthly")
    with pytest.raises(
        SiteError, match=re.escape("fct_cash_bridge_monthly has no rows")
    ):
        collect(db)


def test_empty_journal_is_a_clean_error(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    edit(db, "delete from raw.journal_lines")
    with pytest.raises(SiteError, match=re.escape("raw.journal_lines has no rows")):
        collect(db)


@pytest.mark.parametrize("name", ["ASSETS", "LIABILITIES", "EQUITY"])
def test_missing_sheet_section_gives_an_na_line(tmp_path: Path, name: str) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    edit(
        db,
        "delete from rpt_balance_sheet_monthly "
        f"where period = '2025-02' and report_section = '{name}'",
    )
    out = tmp_path / "site"
    write_site(db, out, dummy_docs(tmp_path / "docs.html"))
    walk = (out / "walkthrough.html").read_text(encoding="utf-8")
    assert f"Assets minus liabilities minus equity: n/a (no {name} row)." in walk


def test_empty_sheet_lists_every_missing_section(tmp_path: Path) -> None:
    db = tiny_db(tmp_path / "tiny.duckdb")
    edit(db, "delete from rpt_balance_sheet_monthly")
    out = tmp_path / "site"
    write_site(db, out, dummy_docs(tmp_path / "docs.html"))
    walk = (out / "walkthrough.html").read_text(encoding="utf-8")
    assert "n/a (no ASSETS, LIABILITIES, EQUITY row)." in walk


def build(tmp_path: Path) -> tuple[Path, Path, Path]:
    db = tiny_db(tmp_path / "tiny.duckdb")
    docs = dummy_docs(tmp_path / "docs.html")
    return db, docs, tmp_path / "site"


def test_linked_out_folder_is_refused(tmp_path: Path) -> None:
    db, docs, out = build(tmp_path)
    real = tmp_path / "real"
    real.mkdir()
    out.symlink_to(real, target_is_directory=True)
    with pytest.raises(SiteError, match=re.escape(f"refusing a linked folder: {out}")):
        write_site(db, out, docs)
    assert list(real.iterdir()) == []


def test_linked_docs_folder_is_refused(tmp_path: Path) -> None:
    db, docs, out = build(tmp_path)
    real = tmp_path / "real"
    real.mkdir()
    out.mkdir()
    (out / "dbt-docs").symlink_to(real, target_is_directory=True)
    with pytest.raises(
        SiteError, match=re.escape(f"refusing a linked folder: {out / 'dbt-docs'}")
    ):
        write_site(db, out, docs)
    assert list(real.iterdir()) == []


def test_roundabout_out_path_still_checks_links(tmp_path: Path) -> None:
    db, docs, out = build(tmp_path.resolve())
    real = tmp_path / "real"
    real.mkdir()
    out.mkdir()
    (out / "dbt-docs").symlink_to(real, target_is_directory=True)
    roundabout = out / "missing" / ".."
    message = f"refusing a linked folder: {out / 'dbt-docs'}"
    with pytest.raises(SiteError, match=re.escape(message)):
        write_site(db, roundabout, docs)
    assert list(real.iterdir()) == []
    assert not (out / "missing").exists()


def test_roundabout_path_to_a_linked_out_folder(tmp_path: Path) -> None:
    db, docs, out = build(tmp_path.resolve())
    real = tmp_path / "real"
    real.mkdir()
    out.symlink_to(real, target_is_directory=True)
    roundabout = tmp_path.resolve() / "zz" / ".." / "site"
    message = f"refusing a linked folder: {roundabout}"
    with pytest.raises(SiteError, match=re.escape(message)):
        write_site(db, roundabout, docs)
    assert list(real.iterdir()) == []
    assert not (tmp_path / "zz").exists()


@pytest.mark.parametrize("name", FILES)
def test_linked_file_is_refused_and_target_untouched(tmp_path: Path, name: str) -> None:
    db, docs, out = build(tmp_path)
    out.mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    (out / name).symlink_to(victim)
    with pytest.raises(
        SiteError, match=re.escape(f"refusing a linked path: {out / name}")
    ):
        write_site(db, out, docs)
    assert victim.read_text(encoding="utf-8") == "keep"
    assert not (out / "dbt-docs" / "index.html").exists()


def test_linked_docs_file_is_refused(tmp_path: Path) -> None:
    db, docs, out = build(tmp_path)
    (out / "dbt-docs").mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    (out / "dbt-docs" / "index.html").symlink_to(victim)
    with pytest.raises(SiteError, match=re.escape("refusing a linked path")):
        write_site(db, out, docs)
    assert victim.read_text(encoding="utf-8") == "keep"
    assert not (out / "index.html").exists()


def test_foreign_file_stays_and_folder_at_a_target_is_refused(tmp_path: Path) -> None:
    db, docs, out = build(tmp_path)
    out.mkdir()
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    write_site(db, out, docs)
    assert (out / "notes.txt").read_text(encoding="utf-8") == "mine"
    other = tmp_path / "other"
    (other / "limits.html").mkdir(parents=True)
    with pytest.raises(
        SiteError, match=re.escape(f"not a regular file: {other / 'limits.html'}")
    ):
        write_site(db, other, docs)
    assert not (other / "index.html").exists()


def test_out_that_is_a_file_is_refused(tmp_path: Path) -> None:
    db, docs, out = build(tmp_path)
    out.write_text("x", encoding="utf-8")
    with pytest.raises(SiteError, match=re.escape(f"not a folder: {out}")):
        write_site(db, out, docs)


def test_missing_docs_file_is_refused_before_any_write(tmp_path: Path) -> None:
    db, _, out = build(tmp_path)
    missing = tmp_path / "none.html"
    with pytest.raises(
        SiteError, match=re.escape(f"dbt docs file not found: {missing}")
    ):
        write_site(db, out, missing)
    assert not out.exists()


def test_failed_docs_copy_leaves_old_files_and_no_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, docs, out = build(tmp_path)
    write_site(db, out, docs)
    before = {p.name: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    docs.write_text("<!doctype html><title>new</title>", encoding="utf-8")

    def broken(source: Path, target: Path) -> None:
        Path(target).write_text("half", encoding="utf-8")
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copyfile", broken)
    with pytest.raises(OSError, match="disk full"):
        write_site(db, out, docs)
    after = {p.name: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert after == before
    assert not list(out.rglob("*.tmp"))


def test_docs_copy_is_written_before_the_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, docs, out = build(tmp_path)
    order: list[str] = []
    real = site.save

    def spy(path: Path, write: Callable[[Path], object]) -> None:
        order.append(path.name if path.parent == out else f"docs/{path.name}")
        real(path, write)

    monkeypatch.setattr(site, "save", spy)
    write_site(db, out, docs)
    assert order == [
        "docs/index.html",
        "style.css",
        "index.html",
        "walkthrough.html",
        "limits.html",
    ]


def test_rewrite_replaces_files_and_leaves_no_temp(tmp_path: Path) -> None:
    db, docs, out = build(tmp_path)
    write_site(db, out, docs)
    (out / "index.html").write_text("old", encoding="utf-8")
    write_site(db, out, docs)
    assert "journal lines" in (out / "index.html").read_text(encoding="utf-8")
    assert not list(out.rglob("*.tmp"))
