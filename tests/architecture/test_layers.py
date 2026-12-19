"""Import rules of the architecture, read from the source with ast.

Dependencies point inwards only: cli -> adapters -> application -> domain. Every import statement counts,
also one inside a function or under `if TYPE_CHECKING:`, and so does every relative import.

- A layer imports only itself and the layers inside it. Modules outside the four layer packages, such
  as `finishproof.__main__`, count as the outermost layer. The root package `finishproof` counts as the
  innermost, because importing any module of the package runs it first.
- The domain imports only `finishproof.domain` and a few harmless standard modules, and it does not use
  the names `__import__`, `exec`, `eval` and `compile`, which import or run code that no import statement
  shows. The root package is held to the same rule, for the same reason.
- Every module at or below `finishproof.domain.verifier` reaches no module named solver, constraints,
  verdict or threshold, neither directly nor through other modules. Importing a module also runs the
  packages that contain it, so these count as reached.
- No module imports with `*`, which hides what it takes.
- Every directory that holds Python files, directly or further down, has an `__init__.py`. Without it the
  directory is a namespace package, which the build leaves out and which is easy to overlook here.

The checker finds mistakes, not sabotage: code written to hide an import, say through `getattr` on
`builtins` or a name built at run time, gets past it.
"""

import ast
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent

import pytest

PACKAGE = "finishproof"
DOMAIN = PACKAGE + ".domain"
SOURCE = Path(__file__).resolve().parents[2] / "src" / PACKAGE
LAYERS = ("domain", "application", "adapters", "cli")
ROOT_RANK = -1
DOMAIN_STANDARD_MODULES = frozenset(
    {
        "dataclasses",
        "enum",
        "typing",
        "collections",
        "collections.abc",
        "functools",
        "itertools",
        "types",
        "__future__",
    }
)
DOMAIN_FORBIDDEN_NAMES = frozenset({"__import__", "exec", "eval", "compile"})
VERIFIER = DOMAIN + ".verifier"
UNREACHABLE_FROM_VERIFIER = frozenset({"solver", "constraints", "verdict", "threshold"})


@dataclass(frozen=True)
class Import:
    target: str | None
    line: int
    written: str
    wildcard: bool = False


@dataclass(frozen=True)
class NameUse:
    name: str
    line: int


@dataclass(frozen=True)
class Module:
    name: str
    imports: tuple[Import, ...]
    forbidden_names: tuple[NameUse, ...] = ()


@dataclass(frozen=True)
class Violation:
    rule: str
    module: str
    target: str
    line: int = 0
    via: tuple[str, ...] = ()

    def describe(self) -> str:
        where = f"{self.module}:{self.line}" if self.line else self.module
        route = " via " + " -> ".join(self.via) if self.via else ""
        return f"{where} breaks the {self.rule} rule: {self.target}{route}"


# Reading the imports


def module_name(package_dir: Path, path: Path) -> tuple[str, bool]:
    parts = path.relative_to(package_dir.parent).with_suffix("").parts
    if parts[-1] == "__init__":
        return ".".join(parts[:-1]), True
    return ".".join(parts), False


def relative_base(node: ast.ImportFrom, module: str, is_package: bool) -> str | None:
    """The absolute module that a `from ... import` names before its imported names; None above the top."""
    if node.level == 0:
        return node.module
    package = module.split(".") if is_package else module.split(".")[:-1]
    kept = len(package) - (node.level - 1)
    if kept < 1:
        return None
    return ".".join(package[:kept] + (node.module.split(".") if node.module else []))


def imports_of(tree: ast.AST, module: str, is_package: bool, known: set[str]) -> Iterator[Import]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield Import(alias.name, node.lineno, alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = relative_base(node, module, is_package)
            written = "." * node.level + (node.module or "")
            for alias in node.names:
                if alias.name == "*":
                    yield Import(base, node.lineno, f"from {written} import *", wildcard=True)
                    continue
                if base is None:
                    yield Import(None, node.lineno, written)
                    continue
                # `from p import n` loads the submodule p.n when there is one; otherwise n is a name in p.
                submodule = base + "." + alias.name
                yield Import(submodule if submodule in known else base, node.lineno, written)


def forbidden_names_of(tree: ast.AST) -> Iterator[NameUse]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in DOMAIN_FORBIDDEN_NAMES:
            yield NameUse(node.id, node.lineno)


def scan(package_dir: Path) -> dict[str, Module]:
    files = sorted(package_dir.rglob("*.py"))
    known = {module_name(package_dir, path)[0] for path in files}
    modules = {}
    for path in files:
        name, is_package = module_name(package_dir, path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imports = tuple(imports_of(tree, name, is_package, known))
        modules[name] = Module(name, imports, tuple(forbidden_names_of(tree)))
    return modules


def directories_without_init(package_dir: Path) -> list[str]:
    """Dotted names of the directories that hold Python files, at any depth, but no `__init__.py`."""
    holding = set()
    for path in package_dir.rglob("*.py"):
        directory = path.parent
        while directory != package_dir.parent:
            holding.add(directory)
            directory = directory.parent
    missing = [directory for directory in holding if not (directory / "__init__.py").is_file()]
    return sorted(".".join(directory.relative_to(package_dir.parent).parts) for directory in missing)


# The rules


def is_within(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def rank(name: str) -> int:
    """Position from the inside out. Higher ranks may import lower ones."""
    parts = name.split(".")
    if len(parts) == 1:
        return ROOT_RANK
    return LAYERS.index(parts[1]) if parts[1] in LAYERS else LAYERS.index("cli")


def follows_domain_rule(name: str) -> bool:
    return name == PACKAGE or is_within(name, DOMAIN)


def domain_may_import(target: str) -> bool:
    return is_within(target, DOMAIN) or target in DOMAIN_STANDARD_MODULES


def module_violations(module: Module) -> Iterator[Violation]:
    for imported in module.imports:
        target = imported.target
        if imported.wildcard:
            yield Violation("wildcard", module.name, imported.written, imported.line)
        if target is None:
            yield Violation("relative", module.name, imported.written, imported.line)
        elif follows_domain_rule(module.name):
            if not domain_may_import(target):
                yield Violation("domain", module.name, target, imported.line)
        elif is_within(target, PACKAGE) and rank(target) > rank(module.name):
            yield Violation("layer", module.name, target, imported.line)
    if follows_domain_rule(module.name):
        for used in module.forbidden_names:
            yield Violation("domain", module.name, used.name, used.line)


def enclosing_packages(name: str) -> list[str]:
    parts = name.split(".")
    return [".".join(parts[:end]) for end in range(1, len(parts))]


def loaded_by(name: str, modules: dict[str, Module]) -> list[str]:
    """Modules of the package that run as soon as `name` runs: the packages containing it and its imports."""
    loaded = enclosing_packages(name)
    module = modules.get(name)
    for imported in module.imports if module else ():
        if imported.target is not None and is_within(imported.target, PACKAGE):
            loaded.append(imported.target)
    return loaded


def verifier_violations(modules: dict[str, Module]) -> Iterator[Violation]:
    """Search from every module of the verifier at once, so that each module reached is reported once."""
    starts = sorted(name for name in modules if is_within(name, VERIFIER))
    reached_from: dict[str, str | None] = dict.fromkeys(starts)
    queue = deque(starts)
    while queue:
        current = queue.popleft()
        for loaded in loaded_by(current, modules):
            if loaded not in reached_from:
                reached_from[loaded] = current
                queue.append(loaded)
    for name in sorted(reached_from):
        if UNREACHABLE_FROM_VERIFIER.intersection(name.split(".")[1:]):
            path = route(reached_from, name)
            yield Violation("verifier", path[0], name, via=tuple(path[1:-1]))


def route(reached_from: dict[str, str | None], name: str) -> list[str]:
    """The modules from a module of the verifier to `name`, both included."""
    steps = [name]
    while (step := reached_from[steps[-1]]) is not None:
        steps.append(step)
    return steps[::-1]


def find_violations(modules: dict[str, Module]) -> list[Violation]:
    violations = [violation for module in modules.values() for violation in module_violations(module)]
    return violations + list(verifier_violations(modules))


def check_package(package_dir: Path) -> list[Violation]:
    missing = [Violation("package", name, "no __init__.py") for name in directories_without_init(package_dir)]
    return missing + find_violations(scan(package_dir))


# The real package


def test_the_scan_finds_the_root_package_and_its_layers() -> None:
    names = set(scan(SOURCE))
    assert {PACKAGE, DOMAIN, PACKAGE + ".application", PACKAGE + ".adapters"} <= names


def test_finishproof_follows_the_import_rules() -> None:
    assert [violation.describe() for violation in check_package(SOURCE)] == []


def test_the_verifier_exists_and_imports_of_finishproof_only_the_model_and_the_certificate_types() -> None:
    # Without the module the verifier rule above would pass for want of anything to check.
    verifier = scan(SOURCE)[VERIFIER]
    imported = {one.target for one in verifier.imports if one.target and is_within(one.target, PACKAGE)}
    assert imported == {DOMAIN + ".model", DOMAIN + ".certificate"}


# The checker, given small invented packages

SKELETON = {
    "__init__.py": "",
    "domain/__init__.py": "",
    "application/__init__.py": "",
    "adapters/__init__.py": "",
    "cli/__init__.py": "",
}


def violations_in(tmp_path: Path, files: dict[str, str | None]) -> set[tuple[str, str, str]]:
    """Write the skeleton with `files` on top, where None leaves a file out, and check the result."""
    package_dir = tmp_path / "src" / PACKAGE
    for relative, source in {**SKELETON, **files}.items():
        if source is None:
            continue
        path = package_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(source), encoding="utf-8")
    return {(violation.rule, violation.module, violation.target) for violation in check_package(package_dir)}


def test_a_package_that_keeps_every_rule_has_no_violations(tmp_path: Path) -> None:
    files = {
        "domain/model.py": """
            from __future__ import annotations
            import collections.abc
            import functools, itertools
            from collections import Counter, abc
            from dataclasses import dataclass
            from enum import Enum
            from typing import TYPE_CHECKING
            """,
        "domain/verdict_text.py": "from .model import Enum\n",
        "domain/solver.py": "from . import model\nfrom .verifier import check\n",
        "domain/verifier.py": """
            from . import model
            from .model import Enum
            import finishproof.domain.model
            from finishproof.domain import verdict_text
            """,
        "application/audit.py": """
            import json
            import finishproof
            from finishproof import __version__
            from ..domain import solver
            import finishproof.domain.model as model
            """,
        "application/threshold.py": "from .audit import json\n",
        "adapters/report.py": """
            import json
            from finishproof.application import audit
            from ..domain.model import Enum
            """,
        "cli/main.py": """
            from finishproof import __version__
            from finishproof.adapters import report
            from ..application import threshold
            from ..domain import verifier
            """,
        "__main__.py": "from finishproof.cli.main import main\n",
    }
    assert violations_in(tmp_path, files) == set()


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        pytest.param(
            {"adapters/report.py": "", "application/audit.py": "from finishproof.adapters import report\n"},
            {("layer", "finishproof.application.audit", "finishproof.adapters.report")},
            id="application imports adapters",
        ),
        pytest.param(
            {"cli/main.py": "", "application/audit.py": "import finishproof.cli.main\n"},
            {("layer", "finishproof.application.audit", "finishproof.cli.main")},
            id="dotted import of the cli",
        ),
        pytest.param(
            {"cli/parser.py": "", "adapters/report.py": "from ..cli import parser\n"},
            {("layer", "finishproof.adapters.report", "finishproof.cli.parser")},
            id="relative import of the cli",
        ),
        pytest.param(
            {"adapters/report.py": "", "application/__init__.py": "from ..adapters import report\n"},
            {("layer", "finishproof.application", "finishproof.adapters.report")},
            id="relative import in a package init",
        ),
        pytest.param(
            {"adapters/report.py": "def late():\n    from finishproof.cli import main\n"},
            {("layer", "finishproof.adapters.report", "finishproof.cli")},
            id="import inside a function",
        ),
        pytest.param(
            {"helpers.py": "", "application/audit.py": "from .. import helpers\n"},
            {("layer", "finishproof.application.audit", "finishproof.helpers")},
            id="module outside the layers",
        ),
    ],
)
def test_a_layer_that_imports_an_outer_layer_is_reported(
    tmp_path: Path, files: dict[str, str], expected: set[tuple[str, str, str]]
) -> None:
    assert violations_in(tmp_path, files) == expected


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        pytest.param(
            {"domain/model.py": "import json\n"}, {("domain", "finishproof.domain.model", "json")}, id="json"
        ),
        pytest.param(
            {"domain/model.py": "from os import path\n"},
            {("domain", "finishproof.domain.model", "os")},
            id="os",
        ),
        pytest.param(
            {"domain/model.py": "import os.path\n"},
            {("domain", "finishproof.domain.model", "os.path")},
            id="os.path",
        ),
        pytest.param(
            {"domain/model.py": "import importlib\n"},
            {("domain", "finishproof.domain.model", "importlib")},
            id="importlib",
        ),
        pytest.param(
            {"application/audit.py": "", "domain/model.py": "from finishproof.application import audit\n"},
            {("domain", "finishproof.domain.model", "finishproof.application.audit")},
            id="application",
        ),
        pytest.param(
            {"adapters/report.py": "", "domain/__init__.py": "from ..adapters import report\n"},
            {("domain", "finishproof.domain", "finishproof.adapters.report")},
            id="relative import of adapters in the domain init",
        ),
        pytest.param(
            {"domain/model.py": "from finishproof import __version__\n"},
            {("domain", "finishproof.domain.model", "finishproof")},
            id="root package",
        ),
        pytest.param(
            {"domain_extra.py": "", "domain/model.py": "import finishproof.domain_extra\n"},
            {("domain", "finishproof.domain.model", "finishproof.domain_extra")},
            id="name that only starts like the domain",
        ),
        pytest.param(
            {
                "adapters/report.py": "",
                "domain/model.py": "from typing import TYPE_CHECKING\n"
                "if TYPE_CHECKING:\n    from ..adapters import report\n",
            },
            {("domain", "finishproof.domain.model", "finishproof.adapters.report")},
            id="import for type checking only",
        ),
        pytest.param(
            {"adapters/report.py": "", "__init__.py": "from finishproof.adapters import report\n"},
            {("domain", "finishproof", "finishproof.adapters.report")},
            id="root package imports adapters",
        ),
        pytest.param(
            {"__init__.py": "import json\n"},
            {("domain", "finishproof", "json")},
            id="root package imports json",
        ),
        pytest.param(
            {"domain/model.py": "solver = __import__('finishproof.domain.solver')\n"},
            {("domain", "finishproof.domain.model", "__import__")},
            id="__import__",
        ),
        pytest.param(
            {"domain/model.py": "exec('import os')\n"},
            {("domain", "finishproof.domain.model", "exec")},
            id="exec",
        ),
        pytest.param(
            {"domain/model.py": "value = eval('1')\n"},
            {("domain", "finishproof.domain.model", "eval")},
            id="eval",
        ),
        pytest.param(
            {"domain/model.py": "code = compile('1', 'model', 'eval')\n"},
            {("domain", "finishproof.domain.model", "compile")},
            id="compile",
        ),
        pytest.param(
            {"domain/model.py": "def later():\n    return eval\n"},
            {("domain", "finishproof.domain.model", "eval")},
            id="name inside a function",
        ),
        pytest.param(
            {"__init__.py": "run = exec\n"},
            {("domain", "finishproof", "exec")},
            id="root package uses exec",
        ),
    ],
)
def test_a_domain_import_outside_the_domain_and_the_harmless_modules_is_reported(
    tmp_path: Path, files: dict[str, str], expected: set[tuple[str, str, str]]
) -> None:
    assert violations_in(tmp_path, files) == expected


def test_attributes_that_share_a_name_with_exec_or_eval_are_not_reported(tmp_path: Path) -> None:
    files = {"domain/model.py": "def bounds(chain):\n    return chain.eval, chain.compile, chain.exec\n"}
    assert violations_in(tmp_path, files) == set()


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        pytest.param(
            {"domain/solver.py": "", "domain/verifier.py": "from . import solver\n"},
            {("verifier", VERIFIER, "finishproof.domain.solver")},
            id="directly",
        ),
        pytest.param(
            {
                "domain/constraints.py": "",
                "domain/model.py": "from .constraints import Bound\n",
                "domain/verifier.py": "from .model import Step\n",
            },
            {("verifier", VERIFIER, "finishproof.domain.constraints")},
            id="through another module",
        ),
        pytest.param(
            {
                "domain/verdict.py": "",
                "domain/__init__.py": "from . import verdict\n",
                "domain/verifier.py": "",
            },
            {("verifier", VERIFIER, "finishproof.domain.verdict")},
            id="through its own package",
        ),
        pytest.param(
            {"domain/solver.py": "", "__init__.py": "from .domain import solver\n", "domain/verifier.py": ""},
            {("verifier", VERIFIER, "finishproof.domain.solver")},
            id="through the root package",
        ),
        pytest.param(
            {"domain/threshold.py": "", "domain/verifier.py": "import finishproof.domain.threshold\n"},
            {("verifier", VERIFIER, "finishproof.domain.threshold")},
            id="dotted import",
        ),
        pytest.param(
            {"domain/verifier.py": "import finishproof.domain.solver\n"},
            {("verifier", VERIFIER, "finishproof.domain.solver")},
            id="dotted import of a missing file",
        ),
        pytest.param(
            {
                "domain/solver/__init__.py": "",
                "domain/solver/core.py": "",
                "domain/verifier.py": "from .solver.core import shortest_paths\n",
            },
            {
                ("verifier", VERIFIER, "finishproof.domain.solver"),
                ("verifier", VERIFIER, "finishproof.domain.solver.core"),
            },
            id="module inside a solver package",
        ),
        pytest.param(
            {
                "application/threshold.py": "",
                "domain/verifier.py": "from finishproof.application import threshold\n",
            },
            {
                ("domain", VERIFIER, "finishproof.application.threshold"),
                ("verifier", VERIFIER, "finishproof.application.threshold"),
            },
            id="threshold use case",
        ),
        pytest.param(
            {
                "domain/solver.py": "",
                "domain/verifier/__init__.py": "",
                "domain/verifier/chain.py": "from ..solver import shortest_paths\n",
            },
            {("verifier", VERIFIER + ".chain", "finishproof.domain.solver")},
            id="module of a verifier package",
        ),
        pytest.param(
            {
                "domain/constraints.py": "",
                "domain/verifier/__init__.py": "",
                "domain/verifier/steps/__init__.py": "",
                "domain/verifier/steps/walk.py": "from ... import constraints\n",
            },
            {("verifier", VERIFIER + ".steps.walk", "finishproof.domain.constraints")},
            id="module deep inside a verifier package",
        ),
    ],
)
def test_the_verifier_reaching_the_solver_side_is_reported(
    tmp_path: Path, files: dict[str, str], expected: set[tuple[str, str, str]]
) -> None:
    assert violations_in(tmp_path, files) == expected


@pytest.mark.parametrize(
    "files",
    [
        pytest.param(
            {"domain/solver.py": "", "domain/verdict.py": "from .solver import run\n"}, id="no verifier yet"
        ),
        pytest.param(
            {"domain/verifier.py": "", "domain/solver.py": "from . import verifier\n"},
            id="solver uses verifier",
        ),
        pytest.param(
            {"domain/verdict_name.py": "", "domain/verifier.py": "from . import verdict_name\n"},
            id="name that only starts like a forbidden one",
        ),
        pytest.param(
            {
                "domain/model.py": "",
                "domain/solver.py": "from .verifier import check\n",
                "domain/verifier/__init__.py": "from .chain import check\n",
                "domain/verifier/chain.py": "from ..model import Step\n",
            },
            id="verifier package that reaches only the model",
        ),
    ],
)
def test_the_verifier_rule_passes_while_the_verifier_reaches_none_of_those_modules(
    tmp_path: Path, files: dict[str, str]
) -> None:
    assert violations_in(tmp_path, files) == set()


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        pytest.param(
            {"domain/model.py": "from . import *\n"},
            {("wildcard", "finishproof.domain.model", "from . import *")},
            id="relative in the domain",
        ),
        pytest.param(
            {"domain/model.py": "", "application/audit.py": "from finishproof.domain.model import *\n"},
            {("wildcard", "finishproof.application.audit", "from finishproof.domain.model import *")},
            id="absolute in the application",
        ),
        pytest.param(
            {"domain/model.py": "from os import *\n"},
            {
                ("wildcard", "finishproof.domain.model", "from os import *"),
                ("domain", "finishproof.domain.model", "os"),
            },
            id="forbidden module in the domain",
        ),
        pytest.param(
            {"cli/main.py": "def late():\n    from ..adapters import *\n"},
            {("wildcard", "finishproof.cli.main", "from ..adapters import *")},
            id="inside a function",
        ),
        pytest.param(
            {"__init__.py": "from .domain import *\n"},
            {("wildcard", "finishproof", "from .domain import *")},
            id="root package",
        ),
    ],
)
def test_a_wildcard_import_is_reported(
    tmp_path: Path, files: dict[str, str], expected: set[tuple[str, str, str]]
) -> None:
    assert violations_in(tmp_path, files) == expected


NO_INIT = "no __init__.py"


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        pytest.param(
            {"domain/extra/model.py": ""},
            {("package", "finishproof.domain.extra", NO_INIT)},
            id="directory with a module",
        ),
        pytest.param(
            {"domain/extra/inner/__init__.py": "", "domain/extra/inner/model.py": ""},
            {("package", "finishproof.domain.extra", NO_INIT)},
            id="directory with a package below it",
        ),
        pytest.param(
            {"cli/__init__.py": None, "cli/main.py": ""},
            {("package", "finishproof.cli", NO_INIT)},
            id="layer",
        ),
        pytest.param(
            {"__init__.py": None},
            {("package", "finishproof", NO_INIT)},
            id="root package",
        ),
        pytest.param(
            {"domain/solver.py": "", "domain/verifier/chain.py": "from .. import solver\n"},
            {
                ("package", VERIFIER, NO_INIT),
                ("verifier", VERIFIER + ".chain", "finishproof.domain.solver"),
            },
            id="verifier package",
        ),
    ],
)
def test_a_directory_with_python_files_and_no_init_is_reported(
    tmp_path: Path, files: dict[str, str | None], expected: set[tuple[str, str, str]]
) -> None:
    assert violations_in(tmp_path, files) == expected


def test_a_directory_without_python_files_needs_no_init(tmp_path: Path) -> None:
    files = {
        "domain/tables/limits.json": "{}\n",
        "domain/__pycache__/model.cpython-314.pyc": "",
        "domain/model.py": "",
    }
    assert violations_in(tmp_path, files) == set()


def test_a_relative_import_above_the_top_level_package_is_reported(tmp_path: Path) -> None:
    files = {"domain/model.py": "from ... import elsewhere\n"}
    assert violations_in(tmp_path, files) == {("relative", "finishproof.domain.model", "...")}


def test_every_violation_in_one_package_is_reported(tmp_path: Path) -> None:
    files = {
        "__init__.py": "import json\n",
        "domain/solver.py": "",
        "domain/model.py": "import os\nfrom . import solver\n",
        "domain/verifier.py": "from .model import Step\n",
        "application/audit.py": "from finishproof.adapters import report\n",
        "adapters/report.py": "from ..cli import main\nfrom .... import nowhere\n",
        "cli/main.py": "",
    }
    assert violations_in(tmp_path, files) == {
        ("domain", "finishproof", "json"),
        ("domain", "finishproof.domain.model", "os"),
        ("verifier", VERIFIER, "finishproof.domain.solver"),
        ("layer", "finishproof.application.audit", "finishproof.adapters.report"),
        ("layer", "finishproof.adapters.report", "finishproof.cli.main"),
        ("relative", "finishproof.adapters.report", "...."),
    }
