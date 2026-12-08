import argparse
import re
import tempfile
from pathlib import Path

import pytest

from .test_site import load_script


def parse(*args: str) -> argparse.Namespace:
    found: argparse.Namespace = load_script().make_parser().parse_args(list(args))
    return found


def fails(capsys: pytest.CaptureFixture[str], *args: str) -> str:
    with pytest.raises(SystemExit) as stop:
        parse(*args)
    assert stop.value.code == 2
    return capsys.readouterr().err


def test_months_lower_bound_is_one(capsys: pytest.CaptureFixture[str]) -> None:
    assert parse("--months", "1").months == 1
    err = fails(capsys, "--months", "0")
    assert "months must be from 1 to 60, got 0" in err


def test_months_upper_bound_is_sixty(capsys: pytest.CaptureFixture[str]) -> None:
    assert parse("--months", "60").months == 60
    err = fails(capsys, "--months", "61")
    assert "months must be from 1 to 60, got 61" in err


def test_months_negative_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    err = fails(capsys, "--months", "-3")
    assert "months must be from 1 to 60, got -3" in err


def test_months_text_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    err = fails(capsys, "--months", "twelve")
    assert "months must be a whole number, got 'twelve'" in err


def test_size_outside_the_list_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    err = fails(capsys, "--size", "huge")
    assert "invalid choice: 'huge'" in err
    line = err.split("error:", 1)[1]
    assert "choose from" in line
    for name in ("small", "medium", "large"):
        assert name in line


@pytest.mark.parametrize("size", ["small", "medium", "large"])
def test_size_choices_are_accepted(size: str) -> None:
    assert parse("--size", size).size == size


def test_out_expands_a_leading_tilde(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    args = load_script().make_parser().parse_args(["--out=~/site"])
    assert args.out == tmp_path / "site"


def test_a_special_temp_folder_gives_one_clean_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    odd = tmp_path / "a[1]"
    odd.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(odd))
    message = "site build failed: path must not contain"
    with pytest.raises(SystemExit, match=re.escape(message)):
        load_script().main(["--out", str(tmp_path / "site"), "--months", "1"])
    assert not (tmp_path / "site").exists()
