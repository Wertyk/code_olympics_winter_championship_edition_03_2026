"""Compare the register with pytest's own collection, including individual parameters."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = {"Empty": "E", "Malformed": "M", "Huge": "H", "Ambiguous": "A"}


def register() -> dict[str, str]:
    rows: dict[str, str] = {}
    category = ""
    for raw in (ROOT / "EDGE_CASES.md").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("## "):
            category = CATEGORIES[line[3:]]
        if not line.startswith("|") or line.startswith(("| ID ", "|---")):
            continue
        identifier, case, result, test = (cell.strip(" `") for cell in line.strip("|").split("|"))
        assert re.fullmatch(r"[EMHA]-[0-9]{2}", identifier) and identifier.startswith(category), line
        assert identifier not in rows, f"Repeated register row {identifier}"
        assert case and re.match(r"([A-Z][A-Z_]+|Exit [0-4])\b.*§[0-9]", result), line
        rows[identifier] = test
    assert {key[0] for key in rows} == set(CATEGORIES.values())
    return rows


def test_register_matches_every_collected_case(request: pytest.FixtureRequest) -> None:
    # Selections and verbosity flags from the outer run can hide individual parameters.
    env = os.environ.copy()
    env.pop("PYTEST_ADDOPTS", None)
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--color=no", "tests/hostile"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    tests: dict[str, str] = {}
    for line in collected.stdout.splitlines():
        if "::" not in line or line == request.node.nodeid:
            continue
        _, name = line.split("::", 1)
        match = re.fullmatch(r"(test_\w+)\[([EMHA]-[0-9]{2})\]", name)
        assert match, f"Expected a case identifier in {line}"
        test, identifier = match.groups()
        assert identifier not in tests, f"Multiple tests for {identifier}"
        tests[identifier] = test
    assert register() == tests
