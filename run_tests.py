"""Run the FinishProof test suite in its own virtual environment.

Usage: python3 run_tests.py [PYTEST ARGUMENTS]

The environment is .venv next to this file. It is built on the first run and rebuilt only when
requirements-dev.txt or the Python version changes, or when an earlier build did not finish.
Pytest runs in the directory of this file, so paths among its arguments are relative to it.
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
VENV_NAME = ".venv"
REQUIREMENTS_NAME = "requirements-dev.txt"
# Written only after a complete install, so its absence marks an interrupted or failed build.
STAMP_NAME = "run_tests.stamp"
PROGRAM = "run_tests.py"

Paths = collections.namedtuple("Paths", "root venv python stamp requirements")


class SetupError(Exception):
    """The environment could not be prepared. The message says what happened and what to do."""


def version_problem(version_info):
    """Return one line explaining why this Python is too old, or None if it is new enough."""
    if tuple(version_info[:2]) >= REQUIRED_PYTHON:
        return None
    found = ".".join(str(part) for part in version_info[:3])
    needed = ".".join(str(part) for part in REQUIRED_PYTHON)
    return "%s: FinishProof needs Python %s or newer, but this is Python %s." % (PROGRAM, needed, found)


def project_paths(script_path):
    root = os.path.dirname(os.path.realpath(script_path))
    venv = os.path.join(root, VENV_NAME)
    if os.name == "nt":
        python = os.path.join(venv, "Scripts", "python.exe")
    else:
        python = os.path.join(venv, "bin", "python")
    return Paths(
        root=root,
        venv=venv,
        python=python,
        stamp=os.path.join(venv, STAMP_NAME),
        requirements=os.path.join(root, REQUIREMENTS_NAME),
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


def read_requirements(paths):
    try:
        with open(paths.requirements, "rb") as requirements_file:
            return requirements_file.read()
    except OSError as error:
        raise SetupError(
            "%s: cannot read %s (%s).\nRestore the file from the repository, then run again."
            % (PROGRAM, paths.requirements, error.strerror or error)
        )


def remove_environment(paths):
    try:
        if os.path.islink(paths.venv) or os.path.isfile(paths.venv):
            os.remove(paths.venv)
        elif os.path.isdir(paths.venv):
            shutil.rmtree(paths.venv)
    except OSError as error:
        raise SetupError(
            "%s: cannot remove the outdated environment %s (%s).\nDelete it by hand, then run again."
            % (PROGRAM, paths.venv, error.strerror or error)
        )


def create_environment(paths, run):
    try:
        code, _ = run([sys.executable, "-m", "venv", paths.venv], paths.root, True)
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
        % (PROGRAM, REQUIREMENTS_NAME, VENV_NAME, reason)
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


def prepare_environment(paths, version_info, run):
    stamp = environment_stamp(read_requirements(paths), sys.implementation.name, version_info)
    if not needs_rebuild(paths, stamp):
        return
    message = "%s: building %s from %s; later runs reuse it.\n" % (PROGRAM, VENV_NAME, REQUIREMENTS_NAME)
    sys.stdout.write(message)
    sys.stdout.flush()
    remove_environment(paths)
    create_environment(paths, run)
    install_requirements(paths, run)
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


def report(message):
    sys.stderr.write(message + "\n")
    sys.stderr.flush()


def main(arguments, version_info=None, script_path=None, run=None):
    """Prepare the environment, run pytest in it and return pytest's exit code."""
    version_info = sys.version_info if version_info is None else version_info
    problem = version_problem(version_info)
    if problem is not None:
        report(problem)
        return EXIT_SETUP_FAILED
    paths = project_paths(__file__ if script_path is None else script_path)
    run = run_command if run is None else run
    try:
        prepare_environment(paths, version_info, run)
        return run_pytest(paths, arguments, run)
    except SetupError as error:
        report(str(error))
        return EXIT_SETUP_FAILED


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        report("%s: interrupted." % PROGRAM)
        sys.exit(130)
