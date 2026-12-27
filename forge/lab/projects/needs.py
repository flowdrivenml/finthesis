"""Which packages a project asks for, read from its files as text. Nothing is run."""

import ast
import configparser
import json
import os
import re
import sys
import tomllib
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name

from forge.shared.errors import FinThesisError

from . import fetch, preview

_FILE = 1024**2
_NOTEBOOK = 20 * 1024**2  # saved outputs make notebooks large
_CHECKED = tomllib.loads((Path(__file__).with_name("packages.toml")).read_text(encoding="utf-8"))
# Import name to the package that provides it, each one checked.
CHECKED: dict[str, str] = _CHECKED["imports"]
_TOOLS = {canonicalize_name(n) for n in _CHECKED["tools"]["names"]}
_TOOL_FOLDERS = {"test", "tests", "doc", "docs"}
_HEADER = re.compile(r"(?m)^# /// script[ \t]*\n((?:#(?:[ \t].*)?\n)+?)# ///[ \t]*$")
_SOURCES = 2000
# Conda names that pip knows by another name, and things pip cannot install.
_CONDA = {"pytorch": "torch", "py-opencv": "opencv-python", "msgpack-python": "msgpack"}
_NOT_PIP = {
    "cudatoolkit",
    "cuda",
    "cudnn",
    "nodejs",
    "openjdk",
    "r-base",
    "gcc",
    "gxx",
    "cmake",
    "make",
    "mkl",
    "openblas",
    "git",
    "graphviz",
    "libgcc",
    "compilers",
}


@dataclass
class Need:
    name: str
    specifier: str
    source: str
    guess: bool = False
    note: str = ""
    pip: bool = True
    listed: bool = False  # a guess that is on the checked list
    tool: bool = False  # only for tests or documentation
    outside: bool = False  # the chosen notebook does not import it
    used: list[str] = field(default_factory=list[str])  # files that import it


@dataclass
class Needs:
    needs: list[Need] = field(default_factory=list[Need])
    # What the project says about Python, such as ">=3.10", and where.
    python: str = ""
    python_source: str = ""
    warnings: list[str] = field(default_factory=list[str])


def _text(path: Path, limit: int = _FILE) -> str:
    with suppress(OSError):
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= limit:
            return path.read_text(encoding="utf-8", errors="replace")
    return ""


def _toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(_text(path))
    except (tomllib.TOMLDecodeError, RecursionError):
        return {}


def _requirement(value: str, source: str, result: Needs) -> None:
    value = value.strip()
    try:
        parsed = Requirement(value)
    except InvalidRequirement:
        result.needs.append(
            Need(value[:120], "", source, note="A link or path, not a package name.", pip=False)
        )
        return
    if parsed.url:
        result.needs.append(
            Need(
                parsed.name,
                "",
                source,
                note="Installed from a link; FinThesis only uses the package index.",
                pip=False,
            )
        )
        return
    if parsed.marker and not parsed.marker.evaluate({"extra": ""}):
        return
    note = (
        f"The extras [{', '.join(sorted(parsed.extras))}] are not installed."
        if parsed.extras
        else ""
    )
    result.needs.append(Need(parsed.name, str(parsed.specifier), source, note=note))


def _caret(value: str) -> str:
    """Poetry's ^1.2 and ~1.2 as ordinary version limits."""
    if value in {"*", ""}:
        return ""
    if value[0] in "^~":
        parts = re.findall(r"\d+", value)
        if not parts:
            return ""
        numbers = [int(p) for p in parts[:3]]
        if value[0] == "~":
            keep = min(1, len(numbers) - 1)
        else:
            keep = next((i for i, n in enumerate(numbers) if n), len(numbers) - 1)
        upper = [*numbers[:keep], numbers[keep] + 1]
        return f">={value[1:].strip()},<{'.'.join(map(str, upper))}"
    return "==" + value if value[0].isdigit() else value.replace(" ", "")


def _poetry(document: dict[str, Any]) -> dict[str, Any]:
    tool = cast(dict[str, Any], document.get("tool", {}))
    return cast(
        dict[str, Any], cast(dict[str, Any], tool.get("poetry", {})).get("dependencies", {})
    )


def _lock_file(root: Path, result: Needs) -> None:
    project = _toml(root / "pyproject.toml")
    if locked := _toml(root / "uv.lock"):
        packages = cast(list[dict[str, Any]], locked.get("package", []))
        versions = {str(p.get("name")): str(p.get("version", "")) for p in packages}
        for package in packages:
            source = cast(dict[str, Any], package.get("source", {}))
            if source.get("editable") != "." and source.get("virtual") != ".":
                continue
            for item in cast(list[dict[str, Any]], package.get("dependencies", [])):
                name = str(item.get("name"))
                if versions.get(name):
                    result.needs.append(Need(name, "==" + versions[name], "uv.lock"))
    elif locked := _toml(root / "poetry.lock"):
        versions = {
            canonicalize_name(str(p.get("name"))): str(p.get("version", ""))
            for p in cast(list[dict[str, Any]], locked.get("package", []))
        }
        for name in _poetry(project):
            if version := versions.get(canonicalize_name(name)):
                result.needs.append(Need(name, "==" + version, "poetry.lock"))
    elif text := _text(root / "Pipfile.lock"):
        with suppress(ValueError, AttributeError, RecursionError):
            for name, entry in cast(dict[str, Any], json.loads(text)["default"]).items():
                _requirement(name + str(entry.get("version", "")), "Pipfile.lock", result)


def _pyproject(root: Path, result: Needs) -> None:
    document = _toml(root / "pyproject.toml")
    project = cast(dict[str, Any], document.get("project", {}))
    for value in cast(list[object], project.get("dependencies", [])):
        _requirement(str(value), "pyproject.toml", result)
    if not result.needs:
        for name, spec in _poetry(document).items():
            if name != "python":
                value = spec if isinstance(spec, str) else str(spec.get("version", ""))
                _requirement(name + _caret(value), "pyproject.toml", result)


def _requirements(root: Path, result: Needs) -> None:
    files = sorted(root.glob("requirements*.txt"), key=lambda p: (p.name != "requirements.txt", p))
    # Extra files such as requirements-dev.txt are only used when there is no main one.
    if files and files[0].name == "requirements.txt":
        files = files[:1]
    seen: set[Path] = set()

    def read(path: Path) -> None:
        if path in seen or not path.resolve().is_relative_to(root.resolve()):
            return
        seen.add(path)
        for raw in _text(path).splitlines():
            line = re.split(r"(?:^|\s)#", raw)[0].split("--hash")[0].strip().rstrip("\\").strip()
            if included := re.match(r"(?:-r|--requirement)[ =]+(\S+)", line):
                read(path.parent / included[1])
            elif line.startswith(("-e ", "--editable ")):
                target = line.split(None, 1)[1]
                if not target.startswith("."):
                    _requirement(target, path.name, result)
            elif line and not line.startswith("-"):
                _requirement(line, path.name, result)

    for path in files:
        read(path)


def _environment_yml(root: Path, result: Needs) -> None:
    """Only the dependency list is needed, so no YAML package either."""
    for name in ("environment.yml", "environment.yaml"):
        inside, pip_indent = False, -1
        for raw in _text(root / name).splitlines():
            line = raw.split("#")[0].rstrip()
            if not line:
                continue
            indent = len(line) - len(line.lstrip())
            if indent == 0 and not line.startswith("-"):
                inside = line == "dependencies:"
                continue
            if not inside or not line.lstrip().startswith("-"):
                continue
            item = line.lstrip()[1:].strip().strip("\"'")
            if item == "pip:":
                pip_indent = indent
            elif pip_indent >= 0 and indent > pip_indent:
                if not item.startswith("-"):
                    _requirement(item, name, result)
            else:
                pip_indent = -1
                _conda(item.split("::")[-1], name, result)


def _conda(item: str, source: str, result: Needs) -> None:
    found = re.match(r"([A-Za-z0-9_.-]+)\s*(.*)$", item)
    if not found:
        return
    name, rest = found[1].lower(), found[2].strip()
    version = ""
    if pinned := re.match(r"=+\s*([0-9][0-9.]*)", rest):
        version = f"=={pinned[1]}.*" if not rest.startswith("==") else f"=={pinned[1]}"
    elif rest.startswith((">", "<", "!")):
        version = rest.replace(" ", "")
    if name == "python":
        result.python, result.python_source = version, source
    elif name in {"pip", "setuptools", "wheel"}:
        return
    elif name in _NOT_PIP or name.startswith(("r-", "lib")):
        result.needs.append(
            Need(name, "", source, note="A conda package; not available through pip.", pip=False)
        )
    else:
        _requirement(_CONDA.get(name, name) + version, source, result)


def _setup(root: Path, result: Needs) -> None:
    parser = configparser.ConfigParser(interpolation=None)
    with suppress(configparser.Error):
        parser.read_string(_text(root / "setup.cfg"))
        for line in parser.get("options", "install_requires", fallback="").splitlines():
            if line.strip():
                _requirement(line, "setup.cfg", result)
    if result.needs:
        return
    # Parsed, never imported: only a written-out list can be read.
    try:
        tree = ast.parse(_text(root / "setup.py"))
    except (SyntaxError, ValueError, RecursionError):
        return
    lists = {
        target.id: node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "install_requires":
            value = node.value
            if isinstance(value, ast.Name):
                value = lists.get(value.id, value)
            if not isinstance(value, ast.List | ast.Tuple):
                result.warnings.append(
                    "setup.py builds its package list in code, which FinThesis does not run."
                )
                continue
            for item in value.elts:
                if isinstance(item, ast.Constant) and isinstance(item.value, str):
                    _requirement(item.value, "setup.py", result)


def _python_files(root: Path) -> Iterable[Path]:
    count = 0
    for base, folders, names in os.walk(root):
        folders[:] = sorted(
            f for f in folders if f not in fetch.SKIPPED_FOLDERS and not f.startswith(".")
        )
        for name in sorted(names):
            if name.endswith((".py", ".ipynb")) and name not in {"setup.py", "conftest.py"}:
                count += 1
                if count > _SOURCES:
                    return
                yield Path(base, name)


def _cells(path: Path) -> list[preview.PreviewCell]:
    if path.suffix == ".ipynb":
        return preview.parse(_text(path, _NOTEBOOK).encode(), "jupyter").cells
    return [preview.PreviewCell(id="c", kind="code", source=_text(path))]


def _modules(path: Path) -> list[str]:
    return [item.module for item in preview.imports(_cells(path)) if not item.optional]


def _reachable(root: Path, start: Path) -> list[Path]:
    """The notebook and the project's own modules that it imports."""
    found, waiting = list[Path](), [start]
    while waiting and len(found) < _SOURCES:
        path = waiting.pop()
        if path in found:
            continue
        found.append(path)
        for module in _modules(path):
            for base in (path.parent, root, root / "src"):
                if (base / f"{module}.py").is_file():
                    waiting.append(base / f"{module}.py")
                elif (base / module).is_dir():
                    waiting.extend(sorted((base / module).rglob("*.py")))
    return found


def _header(path: Path, where: str) -> tuple[list[object], str]:
    """What a script says it needs in its own `# /// script` lines."""
    found = _HEADER.search(_text(path))
    if not found:
        return [], ""
    text = "".join(line[2:] + "\n" for line in found[1].splitlines())
    try:
        document = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError):
        return [], ""
    wanted = document.get("dependencies", [])
    return (
        cast(list[object], wanted) if isinstance(wanted, list) else [],
        str(document.get("requires-python", "")),
    )


def _headers(root: Path, files: list[Path], result: Needs) -> None:
    """Packages that notebooks list for themselves. The project's files come first."""
    declared = {canonicalize_name(n.name) for n in result.needs}
    asked: dict[str, list[Need]] = {}
    python = ""
    for path in files:
        if path.suffix != ".py":
            continue
        where = path.relative_to(root).as_posix()
        values, wish = _header(path, where)
        python = python or wish
        own = Needs()
        for value in values:
            _requirement(str(value), f"header of {where}", own)
        for need in own.needs:
            key = canonicalize_name(need.name)
            if key not in declared:
                asked.setdefault(key, []).append(need)
    for needs in asked.values():
        first = needs[0]
        if len({n.specifier for n in needs if n.specifier}) > 1:
            first.specifier = ""
            first.note = "Notebooks ask for different versions; the newest is used."
        else:
            first.specifier = next((n.specifier for n in needs if n.specifier), "")
        result.needs.append(first)
    if python and not result.python:
        with suppress(InvalidSpecifier):
            SpecifierSet(python)
            result.python, result.python_source = python, "a notebook's header"


def _tooling(path: str) -> bool:
    parts = path.split("/")
    return (
        bool(_TOOL_FOLDERS & set(parts[:-1]))
        or re.match(r"test_.*\.py$|.*_test\.py$", parts[-1]) is not None
    )


def _local(root: Path) -> set[str]:
    """Every name the project's own files and folders can be imported by."""
    names: set[str] = set()
    for _, folders, files in os.walk(root):
        folders[:] = [f for f in folders if f not in fetch.SKIPPED_FOLDERS and f != ".git"]
        names.update(folders)
        names.update(f.removesuffix(".py") for f in files if f.endswith(".py"))
    return names


def _imports(root: Path, files: list[Path], result: Needs) -> None:
    local = _local(root)
    found: dict[str, list[str]] = {}
    for path in files:
        for module in _modules(path):
            found.setdefault(module, []).append(path.relative_to(root).as_posix())
    known = {canonicalize_name(n.name): n for n in result.needs}
    for module, where in sorted(found.items()):
        if (
            module in sys.stdlib_module_names
            or module in local
            or module.startswith("_")
            or module in {"forge", "finthesis"}
        ):
            continue
        name = CHECKED.get(module, module)
        if need := known.get(canonicalize_name(name)):
            need.used = list(dict.fromkeys(need.used + where))
            continue
        need = Need(
            name,
            "",
            f"imported in {where[0]}",
            guess=True,
            listed=module in CHECKED,
            used=where,
        )
        known[canonicalize_name(name)] = need
        result.needs.append(need)


def _python_wish(root: Path, result: Needs) -> None:
    project = cast(dict[str, Any], _toml(root / "pyproject.toml").get("project", {}))
    wishes = [
        (str(project.get("requires-python", "")), "pyproject.toml"),
        (str(_poetry(_toml(root / "pyproject.toml")).get("python", "")), "pyproject.toml"),
        (_text(root / ".python-version").strip().split("\n")[0], ".python-version"),
        (_text(root / "runtime.txt").strip().removeprefix("python-"), "runtime.txt"),
    ]
    for value, source in wishes:
        value = (
            _caret(value) if value.startswith(("^", "~")) and source == "pyproject.toml" else value
        )
        if not value:
            continue
        if value[0].isdigit():
            value = f"=={'.'.join(value.split('.')[:2])}.*"
        with suppress(InvalidSpecifier):
            SpecifierSet(value)
            result.python, result.python_source = value, source
            return


def detect(root: Path, notebook: str = "") -> Needs:
    """The first kind of file that names packages decides; notebook headers and
    imports fill the gaps. With `notebook`, only what that file imports is wanted."""
    result = Needs()
    chosen = root / notebook if notebook else None
    # A ZIP from GitHub holds everything in one folder.
    with suppress(OSError):
        entries = [e for e in root.iterdir() if not e.name.startswith(".")]
        if len(entries) == 1 and entries[0].is_dir() and not entries[0].is_symlink():
            root = entries[0]
    for read in (_lock_file, _pyproject, _requirements, _environment_yml, _setup):
        read(root, result)
        if result.needs:
            break
    _python_wish(root, result)
    if chosen:
        if not chosen.resolve().is_relative_to(root.resolve()) or not chosen.is_file():
            raise FinThesisError("That notebook is not in the project.")
        files = _reachable(root, chosen)
    else:
        files = list(_python_files(root))
    _headers(root, files, result)
    _imports(root, files, result)
    unique: dict[str, Need] = {}
    for need in result.needs:
        key = canonicalize_name(need.name)
        if key in unique:
            kept = unique[key]
            if need.specifier and kept.specifier != need.specifier:
                kept.specifier = ",".join(filter(None, (kept.specifier, need.specifier)))
            kept.used = list(dict.fromkeys(kept.used + need.used))
        else:
            unique[key] = need
    unique.pop("finthesis", None)
    result.needs = list(unique.values())[:200]
    for need in result.needs:
        need.tool = canonicalize_name(need.name) in _TOOLS or (
            need.guess and bool(need.used) and all(_tooling(u) for u in need.used)
        )
        # A header speaks for its own notebook, whether or not it is imported.
        need.outside = bool(chosen) and not need.used and not need.source.startswith("header")
    return result
