"""The decisions of run_tests.py, tested with fake commands instead of real environments."""

import ast
import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "run_tests.py"
CURRENT = tuple(sys.version_info)


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_tests_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_tests = load_script()


def command_kind(command: list[str]) -> str:
    for kind in ("venv", "pip", "pytest"):
        if command[1:3] == ["-m", kind]:
            return kind
    raise AssertionError(f"unexpected command: {command!r}")


class FakeCommands:
    """Stands in for subprocesses; a successful venv command leaves a python file behind."""

    def __init__(
        self,
        python: str,
        venv_code: int = 0,
        creates_python: bool = True,
        pip_code: int = 0,
        pip_output: str = "",
        pytest_code: int = 0,
        error: OSError | None = None,
    ) -> None:
        self.python = python
        self.venv_code = venv_code
        self.creates_python = creates_python
        self.pip_code = pip_code
        self.pip_output = pip_output
        self.pytest_code = pytest_code
        self.error = error
        self.calls: list[tuple[str, list[str], str]] = []

    def __call__(self, command: list[str], cwd: str, capture: bool) -> tuple[int, str]:
        kind = command_kind(command)
        self.calls.append((kind, list(command), cwd))
        if self.error is not None:
            raise self.error
        if kind == "venv":
            if self.venv_code == 0 and self.creates_python:
                os.makedirs(os.path.dirname(self.python), exist_ok=True)
                Path(self.python).write_text("")
            return self.venv_code, "venv says something\n"
        if kind == "pip":
            return self.pip_code, self.pip_output
        return self.pytest_code, ""

    def kinds(self) -> list[str]:
        return [kind for kind, _, _ in self.calls]


@pytest.fixture
def script(tmp_path: Path) -> str:
    root = tmp_path / "project"
    root.mkdir()
    (root / "requirements-dev.txt").write_text("pytest==9.2.0\n")
    return str(root / "run_tests.py")


@pytest.fixture
def paths(script: str) -> Any:
    return run_tests.project_paths(script)


def build_complete_environment(paths: Any, version_info: tuple = CURRENT) -> None:
    os.makedirs(os.path.dirname(paths.python), exist_ok=True)
    Path(paths.python).write_text("")
    requirements = Path(paths.requirements).read_bytes()
    stamp = run_tests.environment_stamp(requirements, sys.implementation.name, version_info)
    Path(paths.stamp).write_text(stamp)


def stderr_lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().err.splitlines()


# Syntax: old interpreters must be able to parse the file to reach the version check.


def test_the_script_parses_with_the_python_3_7_grammar() -> None:
    ast.parse(SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 7))


def test_the_script_has_no_f_strings_and_no_annotations() -> None:
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    offenders = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.JoinedStr, ast.AnnAssign)):
            offenders.append(node)
        elif isinstance(node, ast.arg) and node.annotation is not None:
            offenders.append(node)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            offenders.append(node)
        elif isinstance(node, ast.ImportFrom) and node.module == "__future__":
            if any(alias.name == "annotations" for alias in node.names):
                offenders.append(node)
    assert [node.lineno for node in offenders] == []


# Version check


@pytest.mark.parametrize(
    "version_info", [(3, 11, 0, "final", 0), (3, 12, 4), (3, 15, 0, "alpha", 1), (4, 0, 0)]
)
def test_python_3_11_and_newer_is_accepted(version_info: tuple) -> None:
    assert run_tests.version_problem(version_info) is None


@pytest.mark.parametrize(
    ("version_info", "found"),
    [((3, 10, 14, "final", 0), "3.10.14"), ((3, 5, 0), "3.5.0"), ((2, 7, 18, "final", 0), "2.7.18")],
)
def test_an_older_python_gets_one_line_with_the_found_and_the_needed_version(
    version_info: tuple, found: str
) -> None:
    problem = run_tests.version_problem(version_info)
    assert problem is not None
    assert "\n" not in problem
    assert found in problem
    assert "3.11" in problem


def test_main_on_an_old_python_prints_one_line_and_exits_2_before_touching_anything(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    commands = FakeCommands(paths.python)
    code = run_tests.main([], version_info=(3, 10, 0, "final", 0), script_path=script, run=commands)
    captured = capsys.readouterr()
    assert code == 2
    assert commands.calls == []
    assert len(captured.err.splitlines()) == 1
    assert "3.10.0" in captured.err
    assert captured.out == ""
    assert not os.path.exists(paths.venv)


# Stamp


def test_the_stamp_is_the_same_for_the_same_requirements_and_python() -> None:
    first = run_tests.environment_stamp(b"pytest==9.2.0\n", "cpython", (3, 12, 1, "final", 0))
    second = run_tests.environment_stamp(b"pytest==9.2.0\n", "cpython", (3, 12, 1, "final", 0))
    assert first == second


def test_the_stamp_changes_when_the_requirements_change() -> None:
    old = run_tests.environment_stamp(b"pytest==9.2.0\n", "cpython", (3, 12, 1, "final", 0))
    new = run_tests.environment_stamp(b"pytest==9.2.1\n", "cpython", (3, 12, 1, "final", 0))
    assert old != new


@pytest.mark.parametrize(
    ("implementation", "version_info"),
    [
        ("cpython", (3, 12, 2, "final", 0)),
        ("cpython", (3, 13, 1, "final", 0)),
        ("pypy", (3, 12, 1, "final", 0)),
    ],
)
def test_the_stamp_changes_when_the_python_changes(implementation: str, version_info: tuple) -> None:
    old = run_tests.environment_stamp(b"pytest==9.2.0\n", "cpython", (3, 12, 1, "final", 0))
    assert run_tests.environment_stamp(b"pytest==9.2.0\n", implementation, version_info) != old


# When to rebuild


def stamp_for(paths: Any) -> str:
    requirements = Path(paths.requirements).read_bytes()
    return run_tests.environment_stamp(requirements, sys.implementation.name, CURRENT)


def test_a_missing_environment_is_built(paths: Any) -> None:
    assert run_tests.needs_rebuild(paths, stamp_for(paths)) is True


def test_a_complete_environment_with_a_matching_stamp_is_reused(paths: Any) -> None:
    build_complete_environment(paths)
    assert run_tests.needs_rebuild(paths, stamp_for(paths)) is False


def test_an_environment_without_a_stamp_is_rebuilt(paths: Any) -> None:
    build_complete_environment(paths)
    os.remove(paths.stamp)
    assert run_tests.needs_rebuild(paths, stamp_for(paths)) is True


def test_an_environment_with_a_different_stamp_is_rebuilt(paths: Any) -> None:
    build_complete_environment(paths, version_info=(3, 11, 0, "alpha", 1))
    assert run_tests.needs_rebuild(paths, stamp_for(paths)) is True


def test_an_environment_without_its_python_is_rebuilt(paths: Any) -> None:
    build_complete_environment(paths)
    os.remove(paths.python)
    assert run_tests.needs_rebuild(paths, stamp_for(paths)) is True


def test_the_environment_lives_in_dot_venv_next_to_the_script(script: str, paths: Any) -> None:
    root = os.path.dirname(os.path.realpath(script))
    assert paths.root == root
    assert paths.venv == os.path.join(root, ".venv")
    assert paths.requirements == os.path.join(root, "requirements-dev.txt")
    assert os.path.dirname(paths.stamp) == paths.venv
    assert os.path.commonpath([paths.python, paths.venv]) == paths.venv


# The whole run, with fake commands


def test_the_first_run_creates_the_environment_installs_and_runs_pytest(script: str, paths: Any) -> None:
    commands = FakeCommands(paths.python, pytest_code=0)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "pytest"]
    venv_command, pip_command, pytest_command = (command for _, command, _ in commands.calls)
    assert venv_command == [sys.executable, "-m", "venv", paths.venv]
    assert pip_command[0] == paths.python
    assert pip_command[-2:] == ["-r", paths.requirements]
    assert pytest_command == [paths.python, "-m", "pytest"]
    assert Path(paths.stamp).read_text() == stamp_for(paths)


def test_a_second_run_only_runs_pytest(script: str, paths: Any) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python))
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["pytest"]


def test_changed_requirements_rebuild_the_environment_from_scratch(script: str, paths: Any) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python))
    leftover = Path(paths.venv) / "leftover.txt"
    leftover.write_text("from the old environment")
    Path(paths.requirements).write_text("pytest==9.2.0\nhypothesis==6.177.1\n")
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "pytest"]
    assert not leftover.exists()


def test_a_half_finished_environment_is_rebuilt_from_scratch(script: str, paths: Any) -> None:
    os.makedirs(os.path.dirname(paths.python))
    Path(paths.python).write_text("")
    leftover = Path(paths.venv) / "half-installed.txt"
    leftover.write_text("interrupted")
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "pytest"]
    assert not leftover.exists()


def test_a_dot_venv_file_in_the_way_is_replaced(script: str, paths: Any) -> None:
    Path(paths.venv).write_text("not a directory")
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "pytest"]


@pytest.mark.parametrize("pytest_code", [0, 1, 5])
def test_extra_arguments_go_to_pytest_unchanged_and_its_exit_code_is_returned(
    script: str, paths: Any, pytest_code: int
) -> None:
    commands = FakeCommands(paths.python, pytest_code=pytest_code)
    arguments = ["-k", "gap and not scenario", "-q", "tests/architecture"]
    assert run_tests.main(arguments, script_path=script, run=commands) == pytest_code
    assert commands.calls[-1][1] == [paths.python, "-m", "pytest"] + arguments


def test_the_script_works_from_any_current_directory(
    script: str, paths: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert [cwd for _, _, cwd in commands.calls] == [paths.root] * 3
    assert os.path.isabs(paths.venv)
    assert os.listdir(elsewhere) == []


def test_a_failed_environment_creation_is_explained_in_at_most_two_lines_and_exits_2(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    commands = FakeCommands(paths.python, venv_code=1)
    assert run_tests.main([], script_path=script, run=commands) == 2
    lines = stderr_lines(capsys)
    assert 1 <= len(lines) <= 2
    assert "venv" in "\n".join(lines)
    assert commands.kinds() == ["venv"]
    assert not os.path.exists(paths.stamp)


def test_an_environment_without_python_after_creation_counts_as_failed(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    commands = FakeCommands(paths.python, creates_python=False)
    assert run_tests.main([], script_path=script, run=commands) == 2
    assert 1 <= len(stderr_lines(capsys)) <= 2
    assert commands.kinds() == ["venv"]


def test_a_failed_install_is_explained_in_at_most_two_lines_and_exits_2(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    pip_output = (
        "WARNING: Retrying (Retry(total=4)) after connection broken\n"
        "ERROR: Could not find a version that satisfies the requirement pytest==9.2.0 (from versions: none)\n"
        "ERROR: No matching distribution found for pytest==9.2.0\n"
    )
    commands = FakeCommands(paths.python, pip_code=1, pip_output=pip_output)
    assert run_tests.main([], script_path=script, run=commands) == 2
    lines = stderr_lines(capsys)
    assert 1 <= len(lines) <= 2
    assert "No matching distribution found for pytest==9.2.0" in lines[0]
    assert commands.kinds() == ["venv", "pip"]
    assert not os.path.exists(paths.stamp)


def test_a_failed_install_is_retried_on_the_next_run(script: str, paths: Any) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python, pip_code=1))
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "pytest"]


def test_a_command_that_cannot_start_is_explained_in_at_most_two_lines_and_exits_2(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    commands = FakeCommands(paths.python, error=FileNotFoundError(2, "No such file or directory"))
    assert run_tests.main([], script_path=script, run=commands) == 2
    assert 1 <= len(stderr_lines(capsys)) <= 2


def test_a_missing_requirements_file_is_explained_and_exits_2(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    os.remove(paths.requirements)
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 2
    lines = stderr_lines(capsys)
    assert 1 <= len(lines) <= 2
    assert "requirements-dev.txt" in lines[0]
    assert commands.calls == []
