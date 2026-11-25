import pytest

from .test_site import load_script


def parse(*args: str) -> object:
    return load_script().make_parser().parse_args(list(args))


def fails(capsys: pytest.CaptureFixture[str], *args: str) -> str:
    with pytest.raises(SystemExit) as stop:
        parse(*args)
    assert stop.value.code == 2
    return capsys.readouterr().err


def test_months_lower_bound_is_one(capsys: pytest.CaptureFixture[str]) -> None:
    assert parse("--months", "1").months == 1  # type: ignore[attr-defined]
    err = fails(capsys, "--months", "0")
    assert "months must be from 1 to 60, got 0" in err


def test_months_upper_bound_is_sixty(capsys: pytest.CaptureFixture[str]) -> None:
    assert parse("--months", "60").months == 60  # type: ignore[attr-defined]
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
    assert "choose from small, medium, large" in err


@pytest.mark.parametrize("size", ["small", "medium", "large"])
def test_size_choices_are_accepted(size: str) -> None:
    assert parse("--size", size).size == size  # type: ignore[attr-defined]
