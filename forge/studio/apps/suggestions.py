"""Tools that fit a project, by plain rules. Nothing leaves this computer.

Every reason states something that was found. Only a bounded part of a project
is read, so large folders stay quick.
"""

import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from forge.lab import environments, projects
from forge.lab.environments import selection
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

FILES = 4000
DEPTH = 6
SOURCES = 200
HEAD = 200_000
LARGE = 100 * 1024**2
SKIP = frozenset(("node_modules", "target", "__pycache__", "venv", "build", "dist"))
LIBRARIES = {
    "torch": "PyTorch",
    "tensorflow": "TensorFlow",
    "sklearn": "scikit-learn",
}
DISTRIBUTIONS = {"torch": "torch", "tensorflow": "tensorflow", "scikit-learn": "sklearn"}
IMPORT = re.compile(r"^\s*(?:from|import)\s+(torch|tensorflow|sklearn)\b", re.MULTILINE)
NATIVE = {".rs": "Rust", ".cpp": "C++", ".cc": "C++", ".cxx": "C++", ".hpp": "C++"}
# Graphics vendors nvtop can watch: Nvidia and AMD.
GPUS = frozenset(("0x10de", "0x1002"))
MAX = 3


@dataclass(frozen=True)
class Signals:
    libraries: tuple[str, ...] = ()
    parquet: int = 0
    native: str = ""
    verilog: str = ""


@dataclass(frozen=True)
class Suggestion:
    tool: str
    reason: str


def _files(root: Path) -> Iterator[Path]:
    count = 0
    for folder, folders, names in os.walk(root):
        depth = len(Path(folder).relative_to(root).parts)
        folders[:] = (
            []
            if depth >= DEPTH
            else sorted(f for f in folders if f not in SKIP and not f.startswith("."))
        )
        for name in sorted(names):
            count += 1
            if count > FILES:
                return
            yield Path(folder) / name


def _head(path: Path) -> str:
    try:
        if not path.is_file() or path.is_symlink():
            return ""
        with path.open("rb") as stream:
            return stream.read(HEAD).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _code(path: Path) -> str:
    """Python source, including the code cells of a Jupyter notebook."""
    text = _head(path)
    if path.suffix != ".ipynb":
        return text
    try:
        cells = json.loads(text)["cells"]
        return "\n".join(
            "".join(cell["source"]) for cell in cells if cell.get("cell_type") == "code"
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return ""


def scan(paths: ProjectPaths, project: projects.Project) -> Signals:
    found: set[str] = set()
    parquet = sources = 0
    native = verilog = ""
    try:
        chosen = environments.selected(project)
        if chosen != environments.STANDARD:
            for item in selection.load(paths, chosen).lock.requested:
                name = canonicalize_name(Requirement(item).name)
                if name in DISTRIBUTIONS:
                    found.add(DISTRIBUTIONS[name])
    except (FinThesisError, OSError, InvalidRequirement):
        pass
    for path in _files(project.directory):
        suffix = path.suffix.lower()
        if suffix in (".py", ".ipynb") and sources < SOURCES:
            sources += 1
            found.update(IMPORT.findall(_code(path)))
        elif suffix == ".parquet" and not path.is_symlink():
            try:
                parquet = max(parquet, path.stat().st_size)
            except OSError:
                pass
        elif suffix in NATIVE or path.name == "Cargo.toml":
            native = native or ("Rust" if path.name == "Cargo.toml" else NATIVE[suffix])
        elif suffix == ".sv":
            verilog = "SystemVerilog"
        elif suffix == ".v" and not verilog:
            # Other languages use .v, so look for a Verilog module.
            text = _head(path)
            if re.search(r"^\s*module\b", text, re.MULTILINE) and "endmodule" in text:
                verilog = "Verilog"
    return Signals(
        libraries=tuple(name for key, name in LIBRARIES.items() if key in found),
        parquet=parquet,
        native=native,
        verilog=verilog,
    )


def graphics_card(sys_drm: Path = Path("/sys/class/drm")) -> bool:
    for vendor in sys_drm.glob("card*/device/vendor"):
        try:
            if vendor.read_text().strip() in GPUS:
                return True
        except OSError:
            continue
    return False


def rules(signals: Signals, *, gpu: bool) -> list[Suggestion]:
    """Every tool that fits, best first. The caller drops installed and hidden ones."""
    found: list[Suggestion] = []
    if signals.libraries:
        reason = f"This project uses {' and '.join(signals.libraries)}."
        found += [Suggestion("mlflow", reason), Suggestion("tensorboard", reason)]
        if gpu:
            found.append(Suggestion("nvtop", reason + " This computer has a graphics card."))
    if signals.parquet >= LARGE:
        size = signals.parquet // 1024**2
        found.insert(
            min(1, len(found)),
            Suggestion("duckdb", f"This project has a Parquet file of {size} MB."),
        )
    if signals.native:
        reason = f"This project has {signals.native} code."
        found += [Suggestion("perf", reason), Suggestion("hotspot", reason)]
    if signals.verilog:
        reason = f"This project has {signals.verilog} files."
        found += [Suggestion("verilator", reason), Suggestion("gtkwave", reason)]
    return found
