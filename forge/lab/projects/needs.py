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

from . import fetch, preview
from .library import _DISTRIBUTIONS  # pyright: ignore[reportPrivateUsage]

_FILE = 1024**2
_SOURCES = 400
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


@dataclass
class Needs:
    needs: list[Need] = field(default_factory=list[Need])
    # What the project says about Python, such as ">=3.10", and where.
    python: str = ""
    python_source: str = ""
    warnings: list[str] = field(default_factory=list[str])


def _text(path: Path) -> str:
    with suppress(OSError):
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= _FILE:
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


def _imports(root: Path, result: Needs) -> None:
    local: set[str] = set()
    found: dict[str, str] = {}
    for path in _python_files(root):
        local |= {path.stem, *path.relative_to(root).parts[:-1]}
        text = _text(path)
        if path.suffix == ".ipynb":
            cells = preview.parse(text.encode(), "jupyter").cells
        else:
            cells = [preview.PreviewCell(id="c", kind="code", source=text)]
        for item in preview.imports(cells):
            if not item.optional:
                found.setdefault(item.module, path.relative_to(root).as_posix())
    known = {canonicalize_name(n.name) for n in result.needs}
    for module, where in sorted(found.items()):
        name = _DISTRIBUTIONS.get(module, module)
        if (
            module in sys.stdlib_module_names
            or module in local
            or module.startswith("_")
            or name == "finthesis"
            or canonicalize_name(name) in known
        ):
            continue
        known.add(canonicalize_name(name))
        result.needs.append(Need(name, "", f"imported in {where}", guess=True))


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


def detect(root: Path) -> Needs:
    """The first kind of file that names packages decides; imports fill the gaps."""
    result = Needs()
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
    _imports(root, result)
    unique: dict[str, Need] = {}
    for need in result.needs:
        key = canonicalize_name(need.name)
        if key in unique and need.specifier and unique[key].specifier != need.specifier:
            unique[key].specifier = ",".join(filter(None, (unique[key].specifier, need.specifier)))
        unique.setdefault(key, need)
    unique.pop("finthesis", None)
    result.needs = list(unique.values())[:200]
    return result
