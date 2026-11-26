import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ledgermart_dbt.loader import load_raw

from .dbt_helpers import run_dbt


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("synthbiz")
    command = [sys.executable, "-P", "-m", "synthbiz", "generate", "--seed", "1"]
    command += ["--months", "2", "--size", "small", "--out", str(folder)]
    subprocess.run(command, check=True, capture_output=True)
    return folder


@pytest.fixture(scope="module")
def loaded(source: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("loaded") / "base.duckdb"
    load_raw(source, db)
    return db


@pytest.fixture
def fresh(loaded: Path, tmp_path: Path) -> Path:
    db = tmp_path / "work.duckdb"
    shutil.copyfile(loaded, db)
    return db


@pytest.fixture(scope="module")
def built(loaded: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    work = tmp_path_factory.mktemp("clean")
    db = work / "clean.duckdb"
    shutil.copyfile(loaded, db)
    results = run_dbt("build", db, work)
    (work / "results.json").write_text(json.dumps(results), encoding="utf-8")
    return {"db": db, "work": work}
