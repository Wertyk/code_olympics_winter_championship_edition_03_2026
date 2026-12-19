"""Run the FinishProof test suite in its own virtual environment.

Usage: python3 run_tests.py [PYTEST ARGUMENTS]
       python3 run_tests.py --mutation

The environment is .test-venv next to this file. It is built on the first run and rebuilt only when
requirements-dev.txt or the Python version changes, or when an earlier build did not finish.
Pytest runs in the directory of this file, so paths among its arguments are relative to it.
Mutation tests use .mutation-venv and requirements-mutation.txt in addition to the test dependencies.

Before installing anything the script writes a marker. It only ever empties an environment that carries
this marker. It also leaves alone the environment whose Python is running this script.
"""

# Old interpreters must be able to parse this file to reach the version check and say what is wrong:
# no f-strings, no annotations, nothing newer than Python 3.5.

import collections
import hashlib
import os
import shutil
import subprocess
import sys

REQUIRED_PYTHON = (3, 11)
EXIT_SETUP_FAILED = 2
VENV_NAME = ".test-venv"
REQUIREMENTS_NAME = "requirements-dev.txt"
# Written only after a complete install, so its absence marks an interrupted or failed build.
STAMP_NAME = "run_tests.stamp"
# Written first and removed never, so even a half-built or half-emptied environment shows whose it is.
MARKER_NAME = "run_tests.marker"
MARKER_TEXT = b"Created by run_tests.py, which may empty and rebuild this directory.\n"
# pip can succeed and still put the packages elsewhere, for example with PIP_TARGET.
REQUIRED_IMPORTS = "import pytest, hypothesis"
PROGRAM = "run_tests.py"

Paths = collections.namedtuple("Paths", "root venv python stamp marker requirements mutation")


class SetupError(Exception):
    """The environment could not be prepared. The message says what happened and what to do."""


def version_problem(version_info):
    """Return one line explaining why this Python is too old, or None if it is new enough."""
    if tuple(version_info[:2]) >= REQUIRED_PYTHON:
        return None
    found = ".".join(str(part) for part in version_info[:3])
    needed = ".".join(str(part) for part in REQUIRED_PYTHON)
    return "%s: FinishProof needs Python %s or newer, but this is Python %s." % (PROGRAM, needed, found)


def project_paths(script_path, mutation=False):
    # type: (str, bool) -> Paths
    root = os.path.dirname(os.path.realpath(script_path))
    venv = os.path.join(root, ".mutation-venv" if mutation else VENV_NAME)
    requirements = "requirements-mutation.txt" if mutation else REQUIREMENTS_NAME
    if os.name == "nt":
        python = os.path.join(venv, "Scripts", "python.exe")
    else:
        python = os.path.join(venv, "bin", "python")
    return Paths(
        root=root,
        venv=venv,
        python=python,
        stamp=os.path.join(venv, STAMP_NAME),
        marker=os.path.join(venv, MARKER_NAME),
        requirements=os.path.join(root, requirements),
        mutation=mutation,
    )


def environment_stamp(requirements, implementation, version_info):
    """Describe what the environment was built from: the requirements and the exact Python."""
    version = ".".join(str(part) for part in version_info)
    digest = hashlib.sha256(requirements).hexdigest()
    return "python %s %s\nrequirements sha256 %s\n" % (implementation, version, digest)


def needs_rebuild(paths, stamp):
    if not os.path.isfile(paths.python):
        return True
    try:
        with open(paths.stamp, "r") as stamp_file:
            return stamp_file.read() != stamp
    except (OSError, UnicodeDecodeError):
        return True


def run_command(command, cwd, capture):
    """Run a command and return its exit code and, if captured, its output."""
    if not capture:
        return subprocess.call(command, cwd=cwd), ""
    completed = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return completed.returncode, completed.stdout.decode("utf-8", "replace")


def read_requirements_file(path):
    # type: (str) -> bytes
    try:
        with open(path, "rb") as requirements_file:
            return requirements_file.read()
    except OSError as error:
        raise SetupError(
            "%s: cannot read %s (%s).\nRestore the file from the repository, then run again."
            % (PROGRAM, path, error.strerror or error)
        )


def read_requirements(paths):
    # type: (Paths) -> bytes
    requirements = read_requirements_file(paths.requirements)
    if paths.mutation:
        # pip follows the -r include, so a change in either file invalidates the stamp.
        requirements += b"\0" + read_requirements_file(os.path.join(paths.root, REQUIREMENTS_NAME))
    return requirements


def is_marked(paths):
    """Whether the environment is a real directory holding the marker that this script writes."""
    # A link could lead the clearing below into a directory that this script never made.
    if os.path.islink(paths.venv) or not os.path.isdir(paths.venv):
        return False
    if os.path.islink(paths.marker) or not os.path.isfile(paths.marker):
        return False
    try:
        with open(paths.marker, "rb") as marker_file:
            return marker_file.read(len(MARKER_TEXT) + 1) == MARKER_TEXT
    except OSError:
        return False


def refuse_unmarked(paths):
    if os.path.lexists(paths.venv) and not is_marked(paths):
        raise SetupError(
            "%s: %s was not created by this script (it has no %s), so it is left untouched.\n"
            "Move or delete it by hand, then run again." % (PROGRAM, paths.venv, MARKER_NAME)
        )


def is_inside(path, directory):
    try:
        return os.path.commonpath([path, directory]) == directory
    except ValueError:
        return False


def runs_inside(paths, executable, prefix):
    """Whether this script was started with the Python of the environment."""
    venv = os.path.normcase(os.path.realpath(paths.venv))
    places = [prefix]
    if executable:
        # The directory, not the file: the python of a venv is usually a link to the base interpreter.
        places.append(os.path.dirname(os.path.abspath(executable)))
    return any(is_inside(os.path.normcase(os.path.realpath(place)), venv) for place in places if place)


def refuse_rebuild_from_inside(paths, executable, prefix):
    if runs_inside(paths, executable, prefix):
        raise SetupError(
            "%s: %s must be rebuilt, but this script runs on the Python inside it.\n"
            "Start it with a Python from outside %s, then run again."
            % (PROGRAM, paths.venv, os.path.basename(paths.venv))
        )


def create_marked_directory(paths):
    try:
        os.mkdir(paths.venv)
        with open(paths.marker, "wb") as marker_file:
            marker_file.write(MARKER_TEXT)
    except OSError as error:
        raise SetupError(
            "%s: cannot create %s (%s).\nMake sure the directory is writable, then run again."
            % (PROGRAM, paths.venv, error.strerror or error)
        )


def clear_environment(paths):
    """Empty a marked environment except for its marker."""
    try:
        # The stamp goes first, so that an environment emptied only in part is never reused.
        if os.path.lexists(paths.stamp):
            os.remove(paths.stamp)
        for name in sorted(os.listdir(paths.venv)):
            path = os.path.join(paths.venv, name)
            if name == MARKER_NAME:
                continue
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
    except OSError as error:
        raise SetupError(
            "%s: cannot empty the outdated environment %s (%s).\nDelete it by hand, then run again."
            % (PROGRAM, paths.venv, error.strerror or error)
        )


def create_environment(paths, executable, run):
    try:
        code, _ = run([executable, "-m", "venv", paths.venv], paths.root, True)
    except OSError:
        code = None
    if code == 0 and os.path.isfile(paths.python):
        return
    package = "python%d.%d-venv" % sys.version_info[:2]
    raise SetupError(
        "%s: could not create the virtual environment %s with python -m venv.\n"
        "Make sure the directory is writable and the venv module is installed "
        "(Debian or Ubuntu: sudo apt install %s), then run again." % (PROGRAM, paths.venv, package)
    )


def last_pip_error(output):
    errors = [line.strip() for line in output.splitlines() if line.strip().startswith("ERROR:")]
    return errors[-1] if errors else ""


def install_requirements(paths, run):
    command = [
        paths.python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
        "-r", paths.requirements,
    ]
    try:
        code, output = run(command, paths.root, True)
    except OSError as error:
        code, output = None, "ERROR: %s" % (error.strerror or error)
    if code == 0:
        return
    reason = last_pip_error(output) or "pip exited with code %s" % code
    raise SetupError(
        "%s: could not install %s into %s: %s\n"
        "Check that this machine can reach PyPI (network, proxy, PIP_INDEX_URL), then run again."
        % (PROGRAM, os.path.basename(paths.requirements), os.path.basename(paths.venv), reason)
    )


def import_check_command(python, mutation=False):
    # type: (str, bool) -> list[str]
    # Isolated mode ignores PYTHONPATH and the user's site-packages: the packages must be in the environment.
    imports = REQUIRED_IMPORTS + (", mutmut.__main__" if mutation else "")
    return [python, "-I", "-c", imports]


def last_line(output, code):
    # type: (str, int | None) -> str
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else "python exited with code %s" % code


def check_imports(paths, run):
    try:
        code, output = run(import_check_command(paths.python, paths.mutation), paths.root, True)
    except OSError as error:
        code, output = None, str(error.strerror or error)
    if code == 0:
        return
    reason = last_line(output, code)
    if paths.mutation:
        raise SetupError(reason)
    raise SetupError(
        "%s: pip finished, but pytest and hypothesis cannot be imported in %s: %s\n"
        "Unset pip settings that install elsewhere (PIP_TARGET, PIP_PREFIX, PIP_ROOT), then run again."
        % (PROGRAM, VENV_NAME, reason)
    )


def write_stamp(paths, stamp):
    try:
        with open(paths.stamp, "w") as stamp_file:
            stamp_file.write(stamp)
    except OSError as error:
        raise SetupError(
            "%s: cannot write %s (%s).\nMake sure the directory is writable, then run again."
            % (PROGRAM, paths.stamp, error.strerror or error)
        )


def prepare_environment(paths, version_info, run, executable, prefix):
    stamp = environment_stamp(read_requirements(paths), sys.implementation.name, version_info)
    refuse_unmarked(paths)
    if not needs_rebuild(paths, stamp):
        return
    refuse_rebuild_from_inside(paths, executable, prefix)
    if not paths.mutation:
        message = "%s: building %s from %s; later runs reuse it.\n" % (PROGRAM, VENV_NAME, REQUIREMENTS_NAME)
        sys.stdout.write(message)
        sys.stdout.flush()
    # refuse_unmarked has made sure that whatever exists under that name carries the marker.
    if os.path.lexists(paths.venv):
        clear_environment(paths)
    else:
        create_marked_directory(paths)
    create_environment(paths, executable, run)
    install_requirements(paths, run)
    check_imports(paths, run)
    write_stamp(paths, stamp)


def run_pytest(paths, arguments, run):
    try:
        code, _ = run([paths.python, "-m", "pytest"] + list(arguments), paths.root, False)
    except OSError as error:
        raise SetupError(
            "%s: cannot start pytest in %s (%s).\nDelete %s, then run again."
            % (PROGRAM, paths.venv, error.strerror or error, paths.venv)
        )
    return code


def run_mutation(paths, run):
    # type: (Paths, collections.abc.Callable[[list[str], str, bool], tuple[int, str]]) -> int
    # A Python incompatibility can surface after import, when mutmut starts its workers.
    command = [paths.python, "-m", "mutmut", "run", "--max-children", "4"]
    print(
        "mutmut checks whether the tests catch changes to the domain code. Allow one to two minutes.",
        flush=True,
    )
    try:
        code, output = run(command, paths.root, True)
    except OSError as error:
        raise SetupError(str(error.strerror or error))
    if code and code != 130:
        raise SetupError(last_line(output, code))
    sys.stdout.write(output)
    return code


def report(message):
    sys.stderr.write(message + "\n")
    sys.stderr.flush()


def main(arguments, version_info=None, script_path=None, run=None, executable=None, prefix=None):
    """Prepare the selected environment and run pytest or mutmut in it."""
    version_info = sys.version_info if version_info is None else version_info
    problem = version_problem(version_info)
    if problem is not None:
        report(problem)
        return EXIT_SETUP_FAILED
    arguments = list(arguments)
    paths = project_paths(__file__ if script_path is None else script_path, arguments == ["--mutation"])
    run = run_command if run is None else run
    executable = sys.executable if executable is None else executable
    prefix = sys.prefix if prefix is None else prefix
    try:
        prepare_environment(paths, version_info, run, executable, prefix)
        if paths.mutation:
            return run_mutation(paths, run)
        return run_pytest(paths, arguments, run)
    except SetupError as error:
        if paths.mutation:
            version = ".".join(str(part) for part in version_info[:3])
            reason = str(error).splitlines()[0]
            report("%s: cannot run mutmut on Python %s: %s" % (PROGRAM, version, reason))
        else:
            report(str(error))
        return EXIT_SETUP_FAILED


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        report("%s: interrupted." % PROGRAM)
        sys.exit(130)
