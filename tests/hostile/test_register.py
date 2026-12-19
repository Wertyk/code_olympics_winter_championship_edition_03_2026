"""Compare the register with pytest's own collection, including individual parameters."""

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from finishproof.domain.verifier import Reason

ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = {"Empty": "E", "Malformed": "M", "Huge": "H", "Ambiguous": "A"}


def register(page: str) -> dict[str, tuple[str, str]]:
    rows: dict[str, tuple[str, str]] = {}
    category = ""
    for raw in page.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            category = CATEGORIES[line[3:]]
        if not line.startswith("|") or line.startswith(("| ID ", "|---")):
            continue
        identifier, case, result, test = (cell.strip(" `") for cell in line.strip("|").split("|"))
        assert re.fullmatch(r"[EMHA]-[0-9]{2}", identifier) and identifier.startswith(category), line
        assert identifier not in rows, f"Repeated register row {identifier}"
        assert case and re.match(r"([A-Z][A-Z_]+|Exit [0-4])\b.*§[0-9]", result), line
        expected = result.partition("§")[0].strip().replace("`", "").replace("−", "-")
        rows[identifier] = test, expected
    assert {key[0] for key in rows} == set(CATEGORIES.values())
    return rows


def expectation(params: dict[str, Any]) -> str:
    if "exits" in params:
        *others, last = map(str, params["exits"])
        choices = ", ".join(others) + " or " if others else ""
        return f"Exit {choices}{last}"
    result, = (params[key] for key in ("error", "reason", "verdict", "result", "expected") if key in params)
    detail = params.get("gap", params.get("cutoff"))
    return result if detail is None else f"{result} {detail}"


def pytest_collection_finish(session: pytest.Session) -> None:
    """Loaded with -p in the collection subprocess so even a selected run sees every parameter."""
    for item in session.items:
        if isinstance(item, pytest.Function) and hasattr(item, "callspec"):
            print(f"Expected {item.nodeid} {expectation(item.callspec.params)}")


def test_register_matches_every_collected_case(request: pytest.FixtureRequest) -> None:
    # Selections and verbosity flags from the outer run can hide individual parameters.
    env = os.environ.copy()
    env.pop("PYTEST_ADDOPTS", None)
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", __name__, "--collect-only", "-q", "--color=no",
         "tests/hostile"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
    )
    assert collected.returncode == 0, collected.stdout + collected.stderr
    tests: dict[str, tuple[str, str]] = {}
    expected = dict(re.findall(r"^Expected (\S+) (.+)$", collected.stdout, re.M))
    for line in collected.stdout.splitlines():
        if "::" not in line or line == request.node.nodeid or line.startswith("Expected "):
            continue
        _, name = line.split("::", 1)
        match = re.fullmatch(r"(test_\w+)\[([EMHA]-[0-9]{2})\]", name)
        assert match, f"Expected a case identifier in {line}"
        test, identifier = match.groups()
        assert identifier not in tests, f"Multiple tests for {identifier}"
        tests[identifier] = test, expected[line]
    page = (ROOT / "EDGE_CASES.md").read_text(encoding="utf-8")
    assert register(page) == tests
    reasons = {expected for test, expected in tests.values() if test == "test_proof_rejected"}
    assert reasons == {reason.value for reason in Reason}
    for original, wrong in (
        ("E_EMPTY", "E_TYPE"), ("R_QUERY", "R_VERDICT"), ("A_PROVEN", "B_PROVEN"),
        ("Exit 2", "Exit 3"), ("Exit 0, 2 or 4", "Exit 0, 2 or 3"), ("[−9, −1]", "[−9, 0]"),
    ):
        changed = page.replace(original, wrong, 1)
        assert changed != page
        with pytest.raises(AssertionError):
            assert register(changed) == tests
