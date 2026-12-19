"""Check the published transcripts, evidence references and counts against this checkout."""

from __future__ import annotations

import ast
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from finishproof.adapters.race_json import read_race
from finishproof.domain.model import Race, Scenario
from finishproof.domain.solver import Solution, solve

from .evidence import assert_reaches, weights
from .oracle import test_audit_against_oracle as audits
from .oracle import test_threshold_against_oracle as thresholds

ROOT = Path(__file__).resolve().parents[1]
CONFIG = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
MUTATION = CONFIG["tool"]["mutmut"]


def document(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def collected() -> list[str]:
    # Running just the document tests must count the same parameters as a full run.
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    env.pop("PYTEST_ADDOPTS", None)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--color=no"],
        cwd=ROOT, env=env, capture_output=True, encoding="utf-8", timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return [line for line in result.stdout.splitlines() if line.startswith("tests/") and "::" in line]


def test_readme_commands_reproduce_the_transcripts_in_order(tmp_path: Path) -> None:
    readme = document("README.md")
    blocks = re.findall(r"^```[^\n]*\n(.*?)^```[ \t]*$", readme, re.M | re.S)
    commands = [
        part for block in blocks if block.startswith("$ ") for part in re.split(r"(?m)^\$ ", block)[1:]
    ]
    assert len(commands) == len(re.findall(r"^\$ ", readme, re.M)) >= 7
    shutil.copytree(ROOT / "examples", tmp_path / "examples")
    shutil.copytree(
        ROOT / "src/finishproof", tmp_path / "src/finishproof", ignore=shutil.ignore_patterns("__pycache__")
    )
    for part in commands:
        command, _, shown = part.partition("\n")
        args = shlex.split(command)
        assert args[:4] == ["PYTHONPATH=src", "python3", "-m", "finishproof"], command
        result = subprocess.run(
            [sys.executable, *args[2:]], cwd=tmp_path, env={**os.environ, "PYTHONPATH": "src"},
            input="", capture_output=True, encoding="ascii", timeout=10,
        )
        code = {"INCONSISTENT": 3, "REJECTED": 4, "finishproof:": 2}.get(shown.split()[0], 0)
        assert result.returncode == code, (command, result.stdout, result.stderr)
        assert result.stdout == ("" if code == 2 else shown), command
        assert result.stderr == (shown if code == 2 else ""), command


def test_readme_labels_the_nonzero_exits_beside_their_examples() -> None:
    readme = document("README.md")
    for number, code in ((3, 4), (4, 3), (5, 2)):
        caption = readme.split(f"**{number}. ", 1)[1].split("```", 1)[0]
        assert re.search(rf"\bexit code {code}\b", caption, re.I)


def table(page: str, header: str) -> list[list[str]]:
    heading = f"| {header} |\n"
    assert page.count(heading) == 1
    _, *rows = page.split(heading)[1].split("\n\n", 1)[0].splitlines()
    return [row.strip("| ").replace("−", "-").split(" | ") for row in rows]


def check_finishes(page: str, race: Race) -> None:
    solution = solve(race)
    assert isinstance(solution, Solution)
    finishes = table(page, "Finish | L | R | a | b | T(A) | T(B) | Gap")
    expected = [("B wins", solution.lower), ("A wins", solution.upper), ("Tie", 0)]
    for (finish, *cells), (label, bound) in zip(finishes, expected, strict=True):
        left, right, a, b, first, second, gap = map(int, cells)
        assert (finish, gap) == (label, bound)
        scenario = Scenario({"left": left, "right": right}, {"A": first, "B": second})
        assert_reaches(race, scenario, gap)
        for observation, error in zip(race.observations, (a, b), strict=True):
            time = observation.reading + scenario.corrections[observation.clock] + error
            assert scenario.times[observation.event] == time
        if finish == "Tie":
            assert solution.tie_scenario is not None
            assert_reaches(race.with_sync_limit("s1", 3), scenario, gap)


def check_lower_chain(page: str, race: Race, solution: Solution) -> None:
    steps = table(page, "Step | Inequality | Weight")
    chain = solution.lower_chain
    assert [row[0] for row in steps] == [f"{step.id}, {step.side.value}" for step in chain] + ["Sum"]
    first, second = race.observations
    assert [row[1] for row in steps] == [
        f"R - T(B) ≤ -({second.reading} - {second.error})",
        f"L - R ≤ {-race.syncs[0].range.lo}",
        f"T(A) - L ≤ {first.reading} + {first.error}",
        f"T(A) - T(B) ≤ {-solution.lower}",
    ]
    values = weights(race, chain)
    assert [int(row[2]) for row in steps] == [*values, sum(values)]
    assert sum(values) == -solution.lower


def check_distances(page: str, race: Race, solution: Solution) -> None:
    distances = table(page, "Values | ZERO | L | R | T(A) | T(B) | Gap")
    assert [row[0] for row in distances] == [
        "Distances from B", "After shifting", "Distances from A", "After shifting",
    ]
    for index, source, scenario, gap in (
        (0, "B", solution.lower_scenario, solution.lower),
        (2, "A", solution.upper_scenario, solution.upper),
    ):
        assert_reaches(race, scenario, gap)
        shifted = [0, scenario.corrections["left"], scenario.corrections["right"],
                   scenario.times["A"], scenario.times["B"]]
        # Undo the shift by anchoring the source at zero. The gap is a difference in both rows.
        raw = [value - scenario.times[source] for value in shifted]
        assert list(map(int, distances[index][1:])) == [*raw, gap]
        assert list(map(int, distances[index + 1][1:])) == [*shifted, gap]


def check_photo_finish_tables(page: str) -> None:
    race = read_race(ROOT / "examples" / "photo_finish.json")
    check_finishes(page, race)
    limited = race.with_sync_limit("s1", 2)
    solution = solve(limited)
    assert isinstance(solution, Solution)
    check_lower_chain(page, limited, solution)
    check_distances(page, limited, solution)


def test_design_tables_match_the_photo_finish_measurements_and_solver() -> None:
    check_photo_finish_tables(document("DESIGN.md"))


@pytest.mark.parametrize(
    ("original", "wrong"),
    [
        ("10003 | 10002", "10004 | 10002"),
        ("Tie | 2 | −1 | 1", "Tie | 2 | −1 | 0"),
        ("−(10005 − 1)", "−(10005 − 2)"),
        ("≤ 2 | 2", "≤ 2 | 3"),
        ("Distances from B | −10002", "Distances from B | −10001"),
        ("After shifting | 0 | −2", "After shifting | 0 | −1"),
    ],
)
def test_a_wrong_number_in_a_design_table_is_detected(original: str, wrong: str) -> None:
    page = document("DESIGN.md")
    assert page.count(original) == 1
    with pytest.raises(AssertionError):
        check_photo_finish_tables(page.replace(original, wrong))


def test_runtime_needs_only_the_documented_python_and_standard_library() -> None:
    project = CONFIG["project"]
    assert project["dependencies"] == []
    assert project["requires-python"] == ">=3.11"
    assert "Python 3.11 or newer" in document("README.md")
    for path in (ROOT / "src/finishproof").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                modules = [node.module]
            else:
                continue
            for module in modules:
                assert module.partition(".")[0] in sys.stdlib_module_names | {"finishproof"}, (path, module)


def test_each_test_named_in_the_evidence_tables_is_collected(collected: list[str]) -> None:
    names = {node.split("::")[-1].partition("[")[0] for node in collected}
    for path in ("TESTING.md", "EDGE_CASES.md"):
        references = set(re.findall(r"\btest_\w+\b(?!\.py\b)", document(path)))
        assert references, path
        assert not references - names, (path, references - names)


def check_count(page: str, label: str, expected: int) -> None:
    counts = re.findall(rf"\b([\d,]+) {re.escape(label)}\b", page)
    assert counts and set(counts) == {f"{expected:,}"}, (label, counts, expected)


def test_published_counts_match_collection_and_oracle_minima(collected: list[str]) -> None:
    readme, testing = document("README.md"), document("TESTING.md")
    guards = sum(node.startswith("tests/test_guards.py::") for node in collected)
    cases = sum(bool(re.fullmatch(r"tests/hostile/.*\[[EMHA]-\d\d\]", node)) for node in collected)
    check_count(readme, "tests", len(collected))
    check_count(readme, "edge cases", cases)
    for page in (readme, testing):
        check_count(page, "guards", guards)
        check_count(page, "distinct audit races", audits.DISTINCT)
        check_count(page, "distinct threshold cases", thresholds.DISTINCT)

    directory, *options = MUTATION["pytest_add_cli_args_test_selection"]
    # Pytest deselects by node ID prefix, including all parameters of the matched test.
    excluded = tuple(option.removeprefix("--deselect=") for option in options)
    domain = [node for node in collected if node.startswith(directory + "/")]
    check_count(testing, "in-process tests", sum(not node.startswith(excluded) for node in domain))
    check_count(testing, "domain modules", len(MUTATION["only_mutate"]))


def mutant_ids(section: str) -> set[tuple[str, int]]:
    rows = re.findall(r"^\| `([^`]+)` \| ([\d,]+) \|", section, re.M)
    entries = [(key, int(number)) for key, numbers in rows for number in numbers.split(",")]
    assert entries and len(entries) == len(set(entries))
    return set(entries)


def test_mutation_totals_match_every_module_and_the_detailed_register() -> None:
    testing = document("TESTING.md")
    survivors, timeouts = map(mutant_ids, document("docs/mutants.md").split("## Timeouts"))
    assert survivors.isdisjoint(timeouts)
    survived = Counter(key.partition(".")[0] for key, _ in survivors)
    expired = Counter(key.partition(".")[0] for key, _ in timeouts)
    modules = {Path(path).stem for path in MUTATION["only_mutate"]}
    assert survived.keys() | expired.keys() <= modules
    totals: dict[str, list[int]] = {}
    for row in re.findall(r"^\| ([^|\n]+(?: \| [\d,]+){4}) \|$", testing.replace("**", ""), re.M):
        module, *counts = row.replace(",", "").split(" | ")
        assert module not in totals
        totals[module] = list(map(int, counts))
    total = totals.pop("Total")
    assert totals.keys() == modules
    for module, (made, killed, alive, slow) in totals.items():
        assert (alive, slow) == (survived[module], expired[module])
        assert made == killed + alive + slow
    assert total == [sum(column) for column in zip(*totals.values())]
    highlights = re.findall(r"(?:`|finishproof\.domain\.)([\w.]+)__mutmut_(\d+)\b", testing)
    assert len(set(highlights)) == 3
    assert {(key, int(number)) for key, number in highlights} <= survivors


def test_local_links_reach_the_documents_and_sections_they_name() -> None:
    pages = {"README.md", "DESIGN.md", "TESTING.md", "EDGE_CASES.md", "SPEC.md", "docs/mutants.md"}
    targets: set[str] = set()
    for page in pages:
        for link in re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)", document(page)):
            if link.startswith("https://"):
                continue
            path, _, anchor = link.partition("#")
            source = ROOT / page
            target = (source.parent / path).resolve() if path else source
            assert target.exists(), (page, link)
            targets.add(target.relative_to(ROOT).as_posix())
            if anchor:
                headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
                assert anchor in {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
    assert pages - {"README.md"} <= targets
