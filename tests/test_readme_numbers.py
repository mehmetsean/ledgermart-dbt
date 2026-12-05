import hashlib
import importlib.util
import json
import math
import re
from pathlib import Path
from types import ModuleType

import pytest

from ledgermart_dbt.pipeline import SEED

from .dbt_helpers import ROOT

README = (ROOT / "README.md").read_text(encoding="utf-8")
WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
}


def said(noun: str) -> set[int]:
    found = re.findall(rf"\b([A-Za-z]+) {noun}\b", README)
    return {WORDS[w.lower()] for w in found if w.lower() in WORDS}


def top_names(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return re.findall(r"^  - name: (\w+)", text, flags=re.MULTILINE)


def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_site_readme", ROOT / "scripts" / "build_site.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bench() -> tuple[list[int], list[float], list[float]]:
    text = (ROOT / "docs" / "benchmark.md").read_text(encoding="utf-8")
    lines = [int(n) for n in re.findall(r"size \w+, (\d+) journal lines", text)]
    rows = re.findall(
        r"^\| (?:trial balance|income statement|balance sheet) \|(.*)$", text, re.M
    )
    cells = [[c.strip() for c in row.strip().strip("|").split("|")] for row in rows]
    dbt = [float(c[1]) for c in cells]
    naive = [float(c[4]) for c in cells]
    assert len(cells) == 3 * len(lines)
    return lines, dbt, naive


def test_singular_test_count_matches_the_folder() -> None:
    files = list((ROOT / "tests" / "singular").glob("*.sql"))
    assert files
    assert said("singular tests") == {len(files)}


def test_metric_count_matches_metrics_yml() -> None:
    names = top_names(ROOT / "models" / "marts" / "metrics.yml")
    assert names
    assert said("metrics") == {len(names)}


def test_semantic_model_count_matches_the_yml() -> None:
    names = top_names(ROOT / "models" / "marts" / "semantic_models.yml")
    assert names
    assert said("semantic models") == {len(names)}


def test_screenshot_count_matches_the_folder() -> None:
    files = list((ROOT / "docs" / "screenshots").glob("*.png"))
    assert files
    assert said("screenshots") == {len(files)}


def test_phone_width_matches_the_browser_check() -> None:
    check = (ROOT / "tools" / "site_check.mjs").read_text(encoding="utf-8")
    widths = {int(n) for n in re.findall(r"width: (\d+), height", check)}
    said_px = {int(n) for n in re.findall(r"\b(\d+) px\b", README)}
    assert said_px
    assert said_px <= widths


def test_build_defaults_match_the_readme() -> None:
    module = script()
    args = module.make_parser().parse_args([])
    found = re.search(r"\(seed (\d+), (\d+) months, (\w+) size\)", README)
    assert found is not None
    assert (int(found[1]), int(found[2]), found[3]) == (
        SEED,
        args.months,
        args.size,
    )


def ranges() -> dict[str, tuple[int, int]]:
    lines, dbt, naive = bench()
    return {
        "seconds": (math.floor(min(dbt)), math.ceil(max(dbt))),
        "milliseconds": (
            math.floor(min(naive) * 100) * 10,
            math.ceil(max(naive) * 100) * 10,
        ),
        "journal lines": (min(lines), max(lines)),
    }


def test_benchmark_ranges_match_the_benchmark_file() -> None:
    for unit, pair in ranges().items():
        found = re.findall(rf"(\d+) to (\d+) {unit}", README)
        assert len(found) == 2
        assert {(int(a), int(b)) for a, b in found} == {pair}


def test_thirty_thousand_matches_the_largest_case() -> None:
    lines, _, _ = bench()
    assert "about thirty thousand journal lines" in README
    assert round(max(lines), -4) == 30000


@pytest.mark.parametrize("name", ["README.md", "docs/spec.md"])
def test_run_count_matches_the_benchmark_file(name: str) -> None:
    record = (ROOT / "docs" / "benchmark.md").read_text(encoding="utf-8")
    runs = re.findall(r"median of (\d+) runs", record)
    text = (ROOT / name).read_text(encoding="utf-8")
    said_runs = re.findall(r"median of (\w+) runs", text)
    assert runs and said_runs
    assert {WORDS[word] for word in said_runs} == {int(n) for n in runs}


OLD_TABLES = "156a047380c98910cf2e51e9f0e0596fad28e02d44b3b69c061f58fafd380dd8"
DATED = [
    "README.md",
    "docs/benchmark.md",
    "docs/spec.md",
    "docs/adr/0015-benchmark.md",
]


def dated_texts() -> dict[str, str]:
    return {name: (ROOT / name).read_text(encoding="utf-8") for name in DATED}


def undated(texts: dict[str, str]) -> list[str]:
    record = texts["docs/benchmark.md"]
    tables = record.split("\n## Results\n")[1].split("\n## Reading\n")[0]
    if hashlib.sha256(tables.encode()).hexdigest() != OLD_TABLES:
        return []
    note = "before the dbt_utils package was added"
    return [name for name, text in texts.items() if note not in text]


def without_hand_note(record: str) -> str:
    kept = [x for x in record.split("\n") if not x.startswith("Note added by hand")]
    assert len(kept) < len(record.split("\n"))
    return "\n".join(kept)


def test_recorded_timings_are_dated_against_the_package() -> None:
    assert undated(dated_texts()) == []


@pytest.mark.parametrize("name", DATED)
def test_old_timings_without_the_date_note_are_caught(name: str) -> None:
    texts = dated_texts()
    texts[name] = texts[name].replace("dbt_utils package was", "package was")
    assert undated(texts) == [name]


def test_a_benchmark_rerun_needs_no_date_note() -> None:
    texts = dated_texts()
    record = without_hand_note(texts["docs/benchmark.md"])
    assert "| 4.657 |" in record
    texts["docs/benchmark.md"] = record.replace("| 4.657 |", "| 4.912 |")
    assert undated(texts) == []


@pytest.mark.parametrize("name", ["README.md", "DATA.md"])
def test_committed_synthetic_numbers_are_named(name: str) -> None:
    golden = "tests/golden/seed1_months2_small.json"
    data = json.loads((ROOT / golden).read_text(encoding="utf-8"))
    assert data["note"].startswith("Synthetic data from synthbiz. All rights")
    text = (ROOT / name).read_text(encoding="utf-8")
    assert golden in text and "docs/screenshots" in text
    assert "No data file" not in text and "No example data file" not in text
    named = [line for line in text.split("\n") if golden in line]
    named = [line for line in named if "docs/screenshots" in line]
    assert named and all("docs/benchmark.md" in line for line in named)
    record = (ROOT / "docs" / "benchmark.md").read_text(encoding="utf-8")
    assert data["note"] in record


def test_check_it_shows_the_home_screenshot() -> None:
    part = README.split("## Check it")[1].split("\n## ")[0]
    assert re.search(r"!\[[^\]]+\]\(docs/screenshots/site-home\.png\)", part)


def test_relative_links_in_the_readme_exist() -> None:
    links = re.findall(r"\]\(([^)#]+)\)", README)
    local = [link for link in links if not link.startswith("https://")]
    assert "docs/screenshots/site-home.png" in local
    for link in local:
        assert (ROOT / link).exists(), link


def test_not_built_items_sit_under_one_bullet() -> None:
    part = README.split("## Honest limits")[1].split("\n## ")[0]
    assert part.count("Not built") == 1
    group = part.split("\n- Not built:\n")[1].split("\n- ")[0]
    items = group.strip("\n").split("\n")
    assert len(items) == 8
    assert all(item.startswith("  - ") for item in items)


def test_browser_check_setup_is_pinned_and_listed() -> None:
    pins = re.findall(r"playwright@([\d.]+)", README)
    assert len(pins) == 1
    folder = "build/browser-check"
    assert f"npm install --prefix {folder} playwright@{pins[0]}" in README
    assert f"{folder}/node_modules/.bin/playwright install chromium" in README
    assert f'BROWSER_CHECK_DIR="$PWD/{folder}" pytest' in README
    assert "build/" in (ROOT / ".gitignore").read_text(encoding="utf-8").split()
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for name in ("playwright", "playwright-core"):
        assert f"- {name} {pins[0]}: Apache-2.0" in notices


ENDS = r"(?:s|es|th|ths|fold)?"
STEMS = [
    "(?:" + "|".join(WORDS) + ")" + ENDS,
    r"(?:first|third|fifth|eighth|ninth|twelfth)s?|second",
    r"(?:thir|four|fif|six|seven|eigh|nine)teen\w*",
    r"(?:twen|thir|for|fif|six|seven|eigh|nine)t(?:y|ie)" + ENDS,
    r"(?:hundred|thousand|million|billion|trillion|dozen|zero|percent)\w*",
    r"(?:doubl|tripl|quadrupl|quintupl|hal[fv]|quarter)\w*",
    r"twice|thrice|once|single|pairs?|couple|dual",
]
NUMBER = re.compile(r"\d[\d,.]*\d|\d|\b(?:" + "|".join(STEMS) + r")\b", re.I)


def opening(text: str = README) -> str:
    return text.split("\n", 1)[1].split("\nA small dbt project")[0]


def golden_tie() -> tuple[int, str, str, int]:
    data = json.loads(
        (ROOT / "tests" / "golden" / "seed1_months2_small.json").read_text(
            encoding="utf-8"
        )
    )
    tb = data["trial_balance_cents"]
    assert len(tb) == data["months"]
    assert all(m["debit"] == m["credit"] > 0 for m in tb.values())
    month = min(tb)
    cents = tb[month]["debit"]
    return data["seed"], month, f"{cents // 100:,}.{cents % 100:02d}", data["months"]


def opening_numbers() -> list[str]:
    singular = len(list((ROOT / "tests" / "singular").glob("*.sql")))
    metrics = len(top_names(ROOT / "models" / "marts" / "metrics.yml"))
    names = {n: w for w, n in WORDS.items()}
    seed, month, amount, months = golden_tie()
    found = [names[singular]] * 2 + [names[metrics]] * 2
    found += [str(seed)] * 2 + [names[months], amount, month[:4]]
    for low, high in ranges().values():
        found += [str(low), str(high)]
    return sorted(found)


def numbers_in(text: str) -> list[str]:
    return sorted(n.lower() for n in NUMBER.findall(text))


def test_opening_has_the_three_parts_in_order() -> None:
    part = opening()
    labels = ["**Problem.**", "**What was measured.**", "**Result.**"]
    spots = [part.find(label) for label in labels]
    assert -1 not in spots and spots == sorted(spots)
    assert len([x for x in part.split("\n") if x.strip()]) == 3


def test_every_number_in_the_opening_comes_from_a_source() -> None:
    seed, month, _, _ = golden_tie()
    assert seed == SEED
    assert month == "2025-01" and "January 2025" in opening()
    assert numbers_in(opening()) == opening_numbers()


def test_opening_keeps_the_benchmark_date_note() -> None:
    part = opening()
    assert "before the dbt_utils package was added" in part
    assert "[docs/benchmark.md](docs/benchmark.md)" in part


def test_number_words_outside_the_sources_are_caught() -> None:
    part = opening()
    for extra in (
        "in twenty checks",
        "half of them",
        "a dozen rows",
        "99 percent",
        "hundreds of runs",
        "dozens of checks",
        "twice as fast",
        "it halved",
        "doubled rows",
        "the fifth month",
        "a tenfold gap",
        "a hundredfold gap",
        "doubling rows",
        "halving the time",
        "tripling it",
        "quadrupling it",
        "the fourteenth test",
        "the fiftieth run",
        "a millionth",
        "the twentieth month",
        "eighteen rows",
        "in the forties",
        "the second month",
        "a single test",
        "a quarterly close",
        "ninety percentages",
    ):
        assert numbers_in(part + extra) != opening_numbers()


@pytest.mark.parametrize(
    "word",
    "ones tens twelves fourth sixth tenth thirteenth eleventh third fifth eighth "
    "ninth twelfth first second fourteen fourteenth nineteenths eighteen twenty "
    "twenties twentieth fiftieth fortieth ninetyfold hundreds hundredth "
    "thousandths millionth billions dozens zeroes percentage double doubled "
    "doubling doubles triple tripling quadrupling quintupled half halves halved "
    "halving halfway quarter quarterly twofold threefold tenfold once twice "
    "thrice single pair pairs couple dual".split(),
)
def test_number_word_forms_match(word: str) -> None:
    assert numbers_in(word) == [word]


@pytest.mark.parametrize(
    "word",
    "seconds month both often tend tenant fortify forte singular manifold "
    "scaffold unfold halt hall onerous someone none gone".split(),
)
def test_ordinary_words_do_not_match(word: str) -> None:
    assert numbers_in(word) == []
