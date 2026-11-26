import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PLAIN = {"type", "threads"}
KEYS = {
    "snowflake": [
        "account",
        "user",
        "password",
        "role",
        "database",
        "warehouse",
        "schema",
    ],
    "databricks": ["host", "http_path", "token", "catalog", "schema"],
}
ENV = re.compile(r"\{\{ env_var\('([A-Z_]+)'\) \}\}")


def read(name: str) -> dict[str, Any]:
    text = (ROOT / "profiles" / f"{name}.yml").read_text(encoding="utf-8")
    parsed: dict[str, Any] = yaml.safe_load(text)
    return parsed


@pytest.mark.parametrize("name", list(KEYS))
def test_profile_holds_only_environment_variables(name: str) -> None:
    parsed = read(name)
    assert list(parsed) == ["ledgermart"]
    profile = parsed["ledgermart"]
    assert sorted(profile) == ["outputs", "target"]
    assert profile["target"] == name
    assert list(profile["outputs"]) == [name]
    output = profile["outputs"][name]
    assert output["type"] == name
    assert output["threads"] == 1
    assert sorted(set(output) - PLAIN) == sorted(KEYS[name])
    for key in KEYS[name]:
        found = ENV.fullmatch(output[key])
        assert found, key
        assert found[1] == f"{name}_{key}".upper()


@pytest.mark.parametrize("name", list(KEYS))
def test_profile_is_labelled_as_never_run(name: str) -> None:
    path = ROOT / "profiles" / f"{name}.yml"
    assert path.read_text("utf-8").splitlines()[0] == "# never run"
    doc = (ROOT / "docs" / "profiles.md").read_text("utf-8")
    title = name.capitalize()
    assert f"## {title} (never run on a real service)" in doc


@pytest.mark.parametrize("name", list(KEYS))
def test_doc_lists_each_variable(name: str) -> None:
    doc = (ROOT / "docs" / "profiles.md").read_text("utf-8")
    section = doc.split(f"## {name.capitalize()} ")[1].split("\n## ")[0]
    listed = re.findall(r"^\| `([A-Z_]+)` \| `([a-z_]+)` \|$", section, re.MULTILINE)
    output = read(name)["ledgermart"]["outputs"][name]
    used = [
        (found[1], key)
        for key, value in output.items()
        if (found := ENV.fullmatch(str(value)))
    ]
    assert used
    assert listed == used
