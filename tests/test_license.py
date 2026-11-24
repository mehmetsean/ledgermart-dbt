import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(os.environ.get("LEDGERMART_LICENSE_TEMPLATE") or "/nonexistent")
SKIP_SUFFIX = {".png", ".pyc"}


def test_license_has_year_and_owner() -> None:
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("Copyright (c) 2026 Mehmet Tuzunkan. All rights reserved.")
    assert "YEAR" not in text


def test_license_matches_template() -> None:
    if not TEMPLATE.is_file():
        pytest.skip("template not available")
    mine = (ROOT / "LICENSE").read_text(encoding="utf-8").splitlines()
    theirs = TEMPLATE.read_text(encoding="utf-8").splitlines()
    assert len(mine) == len(theirs)
    diff = [i for i, (a, b) in enumerate(zip(mine, theirs, strict=True)) if a != b]
    assert diff == [0]
    assert mine[0] == theirs[0].replace("YEAR", "2026")


def test_no_dash_characters_in_tracked_files() -> None:
    bad = (chr(0x2014), chr(0x2013))
    out = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split("\n")
    names = [n for n in out if n]
    if not names:
        pytest.skip("not a git checkout")
    for name in names:
        path = ROOT / name
        if path.suffix in SKIP_SUFFIX or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert not any(c in text for c in bad), name


def test_no_ops_text_in_public_docs() -> None:
    banned = ("state/", "USD", "WAITING_FOR", "money path")
    files = [
        ROOT / "README.md",
        ROOT / "DATA.md",
        ROOT / "THIRD_PARTY_NOTICES.md",
        *(ROOT / "docs").rglob("*.md"),
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not any(b in text for b in banned), path
        assert not re.search(r"\bwill\b", text, re.IGNORECASE), path
        assert not re.search(r"\bPR \d", text), path


def test_pyproject_license_fields() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'license = "LicenseRef-Proprietary"' in text
    assert 'license-files = ["LICENSE"]' in text
    assert "License ::" not in text
