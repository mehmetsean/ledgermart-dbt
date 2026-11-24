import re

from ledgermart_dbt import __version__
from ledgermart_dbt.version import get_version


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", get_version())


def test_version_matches_package() -> None:
    assert get_version() == __version__
