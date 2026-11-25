import csv
import hashlib
import json
import re
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ledgermart_dbt.loader import load_raw
from ledgermart_dbt.second_load import (
    NEW_VENDOR_ID,
    NOTE_NAME,
    SecondLoadError,
    main,
    make_second_load,
)

HEADER = "vendor_id,vendor_name,category,terms_days\n"
THREE = HEADER + "V-1,Alpha,Freight,30\nV-2,Beta,Materials,45\nV-3,Gamma,Freight,30\n"


def folder(
    root: Path, vendors: str | bytes | None, manifest: str | None = "{}"
) -> Path:
    source = root / "src"
    source.mkdir()
    if isinstance(vendors, str):
        (source / "vendors.csv").write_text(vendors, encoding="utf-8")
    elif isinstance(vendors, bytes):
        (source / "vendors.csv").write_bytes(vendors)
    if manifest is not None:
        (source / "manifest.json").write_text(manifest, encoding="utf-8")
    return source


def good(root: Path, vendors: str = THREE) -> Path:
    return folder(root, vendors, json.dumps({"files": {"vendors.csv": "x"}}))


def read_rows(path: Path) -> list[list[str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


def test_three_vendors_get_the_three_invented_changes(tmp_path: Path) -> None:
    source = good(tmp_path)
    dest = tmp_path / "second"
    changes = make_second_load(source, dest)
    assert read_rows(dest / "vendors.csv") == [
        ["vendor_id", "vendor_name", "category", "terms_days"],
        ["V-1", "Alpha Group", "Freight", "30"],
        ["V-2", "Beta", "Materials", "60"],
        ["V-3", "Gamma", "Freight", "30"],
        [NEW_VENDOR_ID, "Invented Supply Co", "Materials", "30"],
    ]
    assert [(c.vendor_id, c.kind, c.old, c.new) for c in changes] == [
        ("V-1", "renamed", "Alpha", "Alpha Group"),
        ("V-2", "terms_days", "45", "60"),
        (NEW_VENDOR_ID, "added", "", "Invented Supply Co"),
    ]


def test_source_is_untouched_and_manifest_is_marked(tmp_path: Path) -> None:
    source = good(tmp_path)
    dest = tmp_path / "second"
    make_second_load(source, dest)
    assert (source / "vendors.csv").read_text(encoding="utf-8") == THREE
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256((dest / "vendors.csv").read_bytes()).hexdigest()
    assert manifest["files"]["vendors.csv"] == digest
    assert manifest["invented_second_load"] is True
    assert "invented" in (dest / NOTE_NAME).read_text(encoding="utf-8")
    assert "invented_second_load" not in (source / "manifest.json").read_text("utf-8")


def test_exact_minimum_of_three_vendors_is_accepted(tmp_path: Path) -> None:
    source = good(tmp_path)
    assert len(make_second_load(source, tmp_path / "second")) == 3


CASES = [
    ("missing", None, "missing file vendors.csv"),
    ("bytes", b"\xff\xfe\x00", "vendors.csv is not valid UTF-8"),
    ("empty", "", "vendors.csv has no header"),
    ("header", "a,b,c,d\n1,2,3,4\n", "header of vendors.csv is not the expected one"),
    ("short", HEADER + "V-1,A,F\n", "row 2 of vendors.csv has 3 field(s)"),
    ("terms", HEADER + "V-1,A,F,x\n", "row 2 of vendors.csv has bad terms_days"),
    (
        "few",
        HEADER + "V-1,A,F,30\nV-2,B,F,30\n",
        "vendors.csv needs at least 3 vendors",
    ),
    (
        "taken",
        THREE + f"{NEW_VENDOR_ID},Z,F,30\n",
        f"vendor id {NEW_VENDOR_ID} already exists",
    ),
]


@pytest.mark.parametrize(("name", "vendors", "message"), CASES)
def test_bad_vendors_file_is_a_clean_error(
    tmp_path: Path, name: str, vendors: str | bytes | None, message: str
) -> None:
    source = good(tmp_path, "")
    (source / "vendors.csv").unlink()
    if vendors is not None:
        mode = "wb" if isinstance(vendors, bytes) else "w"
        with (source / "vendors.csv").open(mode) as handle:
            handle.write(vendors)
    dest = tmp_path / "second"
    with pytest.raises(SecondLoadError, match=f"^{re.escape(message)}$"):
        make_second_load(source, dest)
    assert not dest.exists()


def test_bad_csv_quote_is_a_clean_error(tmp_path: Path) -> None:
    source = good(tmp_path, HEADER + 'V-1,"A,F,30\n')
    with pytest.raises(SecondLoadError, match=r"^vendors\.csv is not valid CSV: "):
        make_second_load(source, tmp_path / "second")


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        (None, "manifest.json is not readable JSON"),
        ("{", "manifest.json is not readable JSON"),
        ("[]", "manifest.json has no files"),
        ('{"files": []}', "manifest.json has no files"),
    ],
)
def test_bad_manifest_is_a_clean_error(
    tmp_path: Path, manifest: str | None, message: str
) -> None:
    source = folder(tmp_path, THREE, manifest)
    dest = tmp_path / "second"
    with pytest.raises(SecondLoadError, match=f"^{re.escape(message)}$"):
        make_second_load(source, dest)
    assert not dest.exists()


def test_existing_destination_is_refused_and_left_alone(tmp_path: Path) -> None:
    source = good(tmp_path)
    dest = tmp_path / "second"
    dest.mkdir()
    (dest / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(SecondLoadError, match=r"^destination second already exists$"):
        make_second_load(source, dest)
    assert [p.name for p in dest.iterdir()] == ["keep.txt"]


def test_cli_prints_changes_and_fails_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = good(tmp_path)
    dest = tmp_path / "second"
    assert main([str(source), str(dest)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines() == [
        "invented change: V-1 renamed",
        "invented change: V-2 terms_days",
        f"invented change: {NEW_VENDOR_ID} added",
    ]
    assert main([str(source), str(dest)]) == 1
    assert (
        capsys.readouterr().out
        == "second load failed: destination second already exists\n"
    )


def test_real_generator_output_loads_after_the_change(
    source: Path, tmp_path: Path
) -> None:
    dest = tmp_path / "second"
    make_second_load(source, dest)
    before = read_rows(source / "vendors.csv")
    counts = load_raw(dest, tmp_path / "db.duckdb")
    assert counts["vendors"] == len(before)


name_text = st.text(alphabet="abcdefgh ", min_size=1, max_size=12).map(str.strip)


@settings(max_examples=40, deadline=None)
@given(
    names=st.lists(name_text.filter(bool), min_size=3, max_size=30),
    terms=st.lists(st.integers(0, 365), min_size=30, max_size=30),
)
def test_property_exactly_three_rows_differ(names: list[str], terms: list[int]) -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        lines = [f"V-{i:04d},{n},Materials,{terms[i]}" for i, n in enumerate(names)]
        source = good(root, HEADER + "\n".join(lines) + "\n")
        make_second_load(source, root / "second")
        old = read_rows(source / "vendors.csv")[1:]
        new = read_rows(root / "second" / "vendors.csv")[1:]
        assert len(new) == len(old) + 1
        changed = [a for a, b in zip(old, new, strict=False) if a != b]
        assert len(changed) == 2
        assert new[-1][0] == NEW_VENDOR_ID
        assert new[2:-1] == old[2:]


def test_dangling_symlink_destination_is_refused_and_not_followed(
    tmp_path: Path,
) -> None:
    source = good(tmp_path)
    target = tmp_path / "elsewhere"
    dest = tmp_path / "second"
    dest.symlink_to(target)
    with pytest.raises(SecondLoadError, match=r"^destination second already exists$"):
        make_second_load(source, dest)
    assert not target.exists()
    assert dest.is_symlink()


def test_symlinks_in_the_source_are_copied_as_links(tmp_path: Path) -> None:
    source = good(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    (source / "link.txt").symlink_to(outside)
    dest = tmp_path / "second"
    make_second_load(source, dest)
    assert (dest / "link.txt").is_symlink()


def test_failed_copy_removes_the_partial_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = good(tmp_path)
    dest = tmp_path / "second"

    def half_copy(src: Path, dst: Path, symlinks: bool) -> None:
        dst.mkdir()
        (dst / "vendors.csv").write_text("partial", encoding="utf-8")
        raise OSError("disk full")

    monkeypatch.setattr("ledgermart_dbt.second_load.shutil.copytree", half_copy)
    with pytest.raises(OSError, match=r"^disk full$"):
        make_second_load(source, dest)
    assert not dest.exists()


def test_cli_reports_an_os_error_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = good(tmp_path)
    dest = tmp_path / "second"

    def half_copy(src: Path, dst: Path, symlinks: bool) -> None:
        dst.mkdir()
        raise OSError("disk full")

    monkeypatch.setattr("ledgermart_dbt.second_load.shutil.copytree", half_copy)
    assert main([str(source), str(dest)]) == 1
    assert capsys.readouterr().out == "second load failed: disk full\n"
    assert not dest.exists()


@pytest.mark.parametrize("name", ["vendors.csv", "manifest.json", NOTE_NAME])
def test_symlinked_input_file_is_refused_and_target_unchanged(
    tmp_path: Path, name: str
) -> None:
    source = good(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    original = (source / name).read_bytes() if (source / name).exists() else None
    if original is not None:
        outside.write_bytes(original)
        (source / name).unlink()
    (source / name).symlink_to(outside)
    before = outside.read_bytes()
    dest = tmp_path / "second"
    with pytest.raises(
        SecondLoadError, match=f"^{re.escape(name)} in the source is a symlink$"
    ):
        make_second_load(source, dest)
    assert outside.read_bytes() == before
    assert not dest.exists()
