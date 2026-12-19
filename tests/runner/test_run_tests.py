"""The decisions of run_tests.py, tested with fake commands instead of real environments."""

import ast
import importlib.util
import io
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

PROJECT = Path(__file__).resolve().parents[2]
SCRIPT = PROJECT / "run_tests.py"
CURRENT = tuple(sys.version_info)


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_tests_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_tests = load_script()


def command_kind(command: list[str]) -> str:
    for kind in ("venv", "pip", "pytest", "mutmut"):
        if command[1:3] == ["-m", kind]:
            return kind
    if command[1:3] == ["-I", "-c"]:
        return "check"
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
        check_code: int = 0,
        pytest_code: int = 0,
        error: OSError | None = None,
    ) -> None:
        self.python = python
        self.venv_code = venv_code
        self.creates_python = creates_python
        self.pip_code = pip_code
        self.pip_output = pip_output
        self.check_code = check_code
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
        if kind == "check":
            missing = "ModuleNotFoundError: No module named 'pytest'\n"
            return self.check_code, missing if self.check_code else ""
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


def write_marker(paths: Any) -> None:
    os.makedirs(paths.venv, exist_ok=True)
    Path(paths.marker).write_bytes(run_tests.MARKER_TEXT)


def build_complete_environment(paths: Any, version_info: tuple = CURRENT) -> None:
    write_marker(paths)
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


def test_the_environment_lives_in_dot_test_venv_next_to_the_script(script: str, paths: Any) -> None:
    root = os.path.dirname(os.path.realpath(script))
    assert paths.root == root
    assert paths.venv == os.path.join(root, ".test-venv")
    assert paths.requirements == os.path.join(root, "requirements-dev.txt")
    assert os.path.dirname(paths.stamp) == paths.venv
    assert os.path.dirname(paths.marker) == paths.venv
    assert paths.marker != paths.stamp
    assert os.path.commonpath([paths.python, paths.venv]) == paths.venv


def test_the_environment_is_ignored_by_git() -> None:
    lines = {line.strip() for line in (PROJECT / ".gitignore").read_text(encoding="utf-8").splitlines()}
    assert lines & {".test-venv", ".test-venv/", "/.test-venv", "/.test-venv/"}


# The whole run, with fake commands


def test_the_first_run_creates_the_environment_installs_checks_and_runs_pytest(
    script: str, paths: Any
) -> None:
    commands = FakeCommands(paths.python, pytest_code=0)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "check", "pytest"]
    venv_command, pip_command, check_command, pytest_command = (command for _, command, _ in commands.calls)
    assert venv_command == [sys.executable, "-m", "venv", paths.venv]
    assert pip_command[0] == paths.python
    assert pip_command[-2:] == ["-r", paths.requirements]
    assert "--isolated" not in pip_command
    assert check_command[0] == paths.python
    assert "pytest" in check_command[-1] and "hypothesis" in check_command[-1]
    assert pytest_command == [paths.python, "-m", "pytest"]
    assert Path(paths.stamp).read_text() == stamp_for(paths)
    assert Path(paths.marker).read_bytes() == run_tests.MARKER_TEXT


def test_a_second_run_only_runs_pytest(script: str, paths: Any) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python))
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["pytest"]


def test_mutation_runs_mutmut_in_its_own_environment_and_leaves_pytest_alone(
    script: str, paths: Any
) -> None:
    requirements = Path(paths.root) / "requirements-mutation.txt"
    requirements.write_text("-r requirements-dev.txt\nmutmut==3.10.0\n")
    build_complete_environment(paths)
    python = paths.python.replace(".test-venv", ".mutation-venv")
    commands = FakeCommands(python)
    assert run_tests.main(["--mutation"], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "check", "mutmut"]
    assert commands.calls[1][1][-2:] == ["-r", str(requirements)]
    assert "mutmut" in commands.calls[2][1][-1]
    assert commands.calls[-1][1][:4] == [python, "-m", "mutmut", "run"]

    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["pytest"]


def test_mutation_reuses_its_environment_until_either_requirements_file_changes(script: str) -> None:
    paths = run_tests.project_paths(script, mutation=True)
    mutation = Path(paths.requirements)
    mutation.write_text("-r requirements-dev.txt\nmutmut==3.10.0\n")
    for changed in (None, mutation, Path(paths.root) / "requirements-dev.txt"):
        if changed:
            changed.write_text(changed.read_text() + "\n")
        commands = FakeCommands(paths.python)
        assert run_tests.main(["--mutation"], script_path=script, run=commands) == 0
        assert commands.kinds() == ["venv", "pip", "check", "mutmut"]
        commands = FakeCommands(paths.python)
        assert run_tests.main(["--mutation"], script_path=script, run=commands) == 0
        assert commands.kinds() == ["mutmut"]


def test_mutation_announces_the_work_and_duration_before_running_mutmut(
    script: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = run_tests.project_paths(script, mutation=True)
    Path(paths.requirements).write_text("mutmut==3.10.0\n")
    commands = FakeCommands(paths.python)

    def observe(command: list[str], cwd: str, capture: bool) -> tuple[int, str]:
        if command_kind(command) == "mutmut":
            notice = output.getvalue().decode("ascii")
            assert len(notice.splitlines()) == 1
            assert "mutmut" in notice and "tests" in notice
            assert "one to two minutes" in notice
        return commands(command, cwd, capture)

    # A buffered stream makes the notice observable here only if the runner has flushed it.
    output = io.BytesIO()
    with io.TextIOWrapper(output, encoding="ascii") as stream, monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", stream)
        assert run_tests.main(["--mutation"], script_path=script, run=observe) == 0
        stream.flush()
        assert len(output.getvalue().splitlines()) == 1
    assert commands.kinds()[-1] == "mutmut"
    assert not capsys.readouterr().err


def test_mutmut_incompatibility_at_startup_is_one_line_even_with_a_traceback(
    script: str, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = run_tests.project_paths(script, mutation=True)
    Path(paths.requirements).write_text("mutmut==3.10.0\n")
    commands = FakeCommands(paths.python)

    def unsupported(command: list[str], cwd: str, capture: bool) -> tuple[int, str]:
        if command_kind(command) == "mutmut":
            return 1, "Traceback (most recent call last):\nRuntimeError: unsupported Python version\n"
        return commands(command, cwd, capture)

    assert run_tests.main(["--mutation"], script_path=script, run=unsupported) == 2
    captured = capsys.readouterr()
    assert len(captured.out.splitlines()) == 1 and "one to two minutes" in captured.out
    assert "Traceback" not in captured.out + captured.err
    assert len(captured.err.splitlines()) == 1
    assert "mutmut" in captured.err and "Python" in captured.err and "unsupported" in captured.err


@pytest.mark.parametrize("failure", ["pip", "check"])
def test_unavailable_mutmut_explains_the_problem_in_one_line_and_exits_2(
    script: str, paths: Any, failure: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (Path(paths.root) / "requirements-mutation.txt").write_text("mutmut==3.10.0\n")
    python = paths.python.replace(".test-venv", ".mutation-venv")
    commands = FakeCommands(python, pip_code=int(failure == "pip"), check_code=int(failure == "check"))
    assert run_tests.main(["--mutation"], script_path=script, run=commands) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.splitlines()) == 1
    assert "mutmut" in captured.err and "Python" in captured.err
    assert commands.kinds()[-1] == failure


def test_changed_requirements_rebuild_the_environment_from_scratch(script: str, paths: Any) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python))
    leftover = Path(paths.venv) / "leftover.txt"
    leftover.write_text("from the old environment")
    Path(paths.requirements).write_text("pytest==9.2.0\nhypothesis==6.177.1\n")
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "check", "pytest"]
    assert not leftover.exists()


def test_a_half_finished_environment_is_rebuilt_from_scratch(script: str, paths: Any) -> None:
    write_marker(paths)
    os.makedirs(os.path.dirname(paths.python))
    Path(paths.python).write_text("")
    leftover = Path(paths.venv) / "half-installed.txt"
    leftover.write_text("interrupted")
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "check", "pytest"]
    assert not leftover.exists()


def test_a_rebuild_keeps_the_marker_and_the_directory(script: str, paths: Any) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python))
    before = os.stat(paths.venv)
    Path(paths.requirements).write_text("pytest==9.2.1\n")
    assert run_tests.main([], script_path=script, run=FakeCommands(paths.python)) == 0
    after = os.stat(paths.venv)
    assert (after.st_dev, after.st_ino) == (before.st_dev, before.st_ino)
    assert Path(paths.marker).read_bytes() == run_tests.MARKER_TEXT


def test_the_marker_is_written_before_the_environment_is_created(script: str, paths: Any) -> None:
    commands = FakeCommands(paths.python)
    marker_seen = []

    def run(command: list[str], cwd: str, capture: bool) -> tuple[int, str]:
        marker_seen.append(Path(paths.marker).read_bytes() == run_tests.MARKER_TEXT)
        return commands(command, cwd, capture)

    assert run_tests.main([], script_path=script, run=run) == 0
    assert commands.kinds()[0] == "venv"
    assert marker_seen == [True] * 4


def test_a_clearing_that_fails_keeps_the_marker_leaves_no_stamp_and_is_retried(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python))
    Path(paths.requirements).write_text("pytest==9.2.1\n")

    def refuse(path: str, *args: Any, **kwargs: Any) -> None:
        raise PermissionError(13, "Permission denied", path)

    with monkeypatch.context() as patched:
        patched.setattr(run_tests.shutil, "rmtree", refuse)
        commands = FakeCommands(paths.python)
        assert run_tests.main([], script_path=script, run=commands) == 2
    assert commands.calls == []
    assert 1 <= len(stderr_lines(capsys)) <= 2
    assert Path(paths.marker).read_bytes() == run_tests.MARKER_TEXT
    assert not os.path.exists(paths.stamp)
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert commands.kinds() == ["venv", "pip", "check", "pytest"]


# Only what the script made is ever removed


def test_a_users_own_dot_venv_is_never_touched(script: str, paths: Any) -> None:
    own = Path(paths.root) / ".venv"
    (own / "bin").mkdir(parents=True)
    (own / "bin" / "python").write_text("the user's interpreter")
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 0
    assert (own / "bin" / "python").read_text() == "the user's interpreter"
    assert all(str(own) not in " ".join(command) for _, command, _ in commands.calls)


def make_unmarked_directory(paths: Any) -> Path:
    Path(paths.venv).mkdir()
    precious = Path(paths.venv) / "notes.txt"
    precious.write_text("mine")
    return precious


def make_unmarked_file(paths: Any) -> Path:
    Path(paths.venv).write_text("not a directory")
    return Path(paths.venv)


def make_wrong_marker(paths: Any) -> Path:
    Path(paths.venv).mkdir()
    Path(paths.marker).write_text("something else")
    return Path(paths.marker)


def make_marker_directory(paths: Any) -> Path:
    os.makedirs(paths.marker)
    precious = Path(paths.marker) / "notes.txt"
    precious.write_text("mine")
    return precious


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(make_unmarked_directory, id="directory without marker"),
        pytest.param(make_unmarked_file, id="file"),
        pytest.param(make_wrong_marker, id="marker with other content"),
        pytest.param(make_marker_directory, id="marker that is a directory"),
    ],
)
def test_a_test_venv_without_the_marker_is_left_untouched_and_exits_2(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str], make: Any
) -> None:
    precious = make(paths)
    content = precious.read_bytes()
    listing = sorted(os.listdir(paths.venv)) if os.path.isdir(paths.venv) else None
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 2
    lines = stderr_lines(capsys)
    assert 1 <= len(lines) <= 2
    assert ".test-venv" in lines[0]
    assert commands.calls == []
    assert precious.read_bytes() == content
    assert (sorted(os.listdir(paths.venv)) if os.path.isdir(paths.venv) else None) == listing


def test_a_test_venv_that_is_a_link_to_a_marked_directory_is_left_untouched_and_exits_2(
    script: str, paths: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / os.path.basename(paths.marker)).write_bytes(run_tests.MARKER_TEXT)
    (elsewhere / "notes.txt").write_text("mine")
    try:
        os.symlink(str(elsewhere), paths.venv, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this system cannot create symbolic links")
    commands = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=commands) == 2
    assert 1 <= len(stderr_lines(capsys)) <= 2
    assert commands.calls == []
    assert sorted(os.listdir(elsewhere)) == sorted([os.path.basename(paths.marker), "notes.txt"])


@pytest.mark.parametrize("inside", ["executable", "prefix"])
def test_a_rebuild_while_running_on_the_python_inside_is_refused_and_exits_2(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str], inside: str
) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python))
    Path(paths.requirements).write_text("pytest==9.2.1\n")
    executable = paths.python if inside == "executable" else sys.executable
    prefix = paths.venv if inside == "prefix" else sys.prefix
    commands = FakeCommands(paths.python)
    code = run_tests.main([], script_path=script, run=commands, executable=executable, prefix=prefix)
    assert code == 2
    lines = stderr_lines(capsys)
    assert 1 <= len(lines) <= 2
    assert ".test-venv" in lines[0]
    assert commands.calls == []
    assert os.path.isfile(paths.python)
    assert os.path.isfile(paths.stamp)


def test_the_python_inside_runs_the_tests_when_no_rebuild_is_needed(script: str, paths: Any) -> None:
    run_tests.main([], script_path=script, run=FakeCommands(paths.python))
    commands = FakeCommands(paths.python)
    code = run_tests.main([], script_path=script, run=commands, executable=paths.python, prefix=paths.venv)
    assert code == 0
    assert commands.kinds() == ["pytest"]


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
    assert [cwd for _, _, cwd in commands.calls] == [paths.root] * 4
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
    assert commands.kinds() == ["venv", "pip", "check", "pytest"]


def test_an_install_that_the_new_python_cannot_import_writes_no_stamp_and_exits_2(
    script: str, paths: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    commands = FakeCommands(paths.python, check_code=1)
    assert run_tests.main([], script_path=script, run=commands) == 2
    lines = stderr_lines(capsys)
    assert 1 <= len(lines) <= 2
    assert "pytest" in lines[0]
    assert commands.kinds() == ["venv", "pip", "check"]
    assert not os.path.exists(paths.stamp)
    retry = FakeCommands(paths.python)
    assert run_tests.main([], script_path=script, run=retry) == 0
    assert retry.kinds() == ["venv", "pip", "check", "pytest"]


# The import check and the settings, with real interpreters


def test_the_import_check_passes_on_a_python_that_has_pytest_and_hypothesis(tmp_path: Path) -> None:
    command = run_tests.import_check_command(sys.executable)
    assert run_tests.run_command(command, str(tmp_path), True)[0] == 0


def test_the_import_check_fails_on_a_python_without_pytest_and_hypothesis(tmp_path: Path) -> None:
    # What pip leaves behind when a setting such as PIP_TARGET sends the packages elsewhere.
    bare = run_tests.project_paths(str(tmp_path / "run_tests.py"))
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", bare.venv], check=True)
    command = run_tests.import_check_command(bare.python)
    assert run_tests.run_command(command, str(tmp_path), True)[0] != 0


def test_proxy_and_index_settings_reach_the_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = {
        "HTTPS_PROXY": "http://proxy.invalid:3128",
        "PIP_INDEX_URL": "https://index.invalid/simple",
        "PIP_EXTRA_INDEX_URL": "https://extra.invalid/simple",
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    show = "import os; print(' '.join(os.environ[name] for name in %r))" % sorted(settings)
    code, output = run_tests.run_command([sys.executable, "-c", show], str(tmp_path), True)
    assert code == 0
    assert output.split() == [settings[name] for name in sorted(settings)]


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
