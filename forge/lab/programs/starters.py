"""New programs, each small and working before it is changed. Nothing is overwritten."""

from __future__ import annotations

import json
import os
import re
import shlex
import unicodedata
from contextlib import suppress
from pathlib import Path

from forge.lab import projects
from forge.lab.projects import imported
from forge.shared.errors import FinThesisError

from . import manifest as manifests
from .manifest import FILE, Language, Manifest

STARTERS = Path(__file__).with_name("starters")
SQL_RUNNER = Path(__file__).with_name("sql_runner.py")
_IGNORED = "# Your own paths, results and builds.\ndata.json\nout/\ntarget/\n__pycache__/\n"


def folder_name(name: str) -> str:
    """A folder for a program's name: letters of any script, digits, '-' and '_'."""
    text = unicodedata.normalize("NFC", name.strip())
    text = "".join(c if c in "-_." or unicodedata.category(c)[0] in "LMN" else "-" for c in text)
    text = re.sub(r"-{2,}", "-", text).strip("-._")
    while len(text.encode()) > 80:
        text = text[:-1]
    if not text:
        raise FinThesisError("Give the program a name with letters or digits.")
    return text


def package_name(folder: str) -> str:
    """A Cargo package name, which must be plain ASCII and not start with a digit."""
    text = re.sub(r"[^A-Za-z0-9_-]+", "-", folder).strip("-_").lower()
    if not text:
        return "program"
    return text if text[0].isalpha() else "program-" + text


def lock_file(package: str) -> str:
    """The tested lock file with this package's name, in Cargo's own order."""
    text = (STARTERS / "rust/Cargo.lock.in").read_text(encoding="utf-8")
    head, *blocks = text.split("[[package]]\n")
    blocks = [b.rstrip("\n").replace('name = "starter"\n', f'name = "{package}"\n') for b in blocks]
    blocks.sort(key=lambda block: re.findall(r'^(?:name|version) = "(.*)"$', block, re.M)[:2])
    return head + "\n\n".join("[[package]]\n" + block for block in blocks) + "\n"


def command(text: str) -> list[str]:
    """Words as typed, split like a shell would, but never given to one."""
    try:
        return shlex.split(text)
    except ValueError as error:
        raise FinThesisError(f"The command cannot be read: {error}.") from error


def _fill(template: str, values: dict[str, str]) -> str:
    text = (STARTERS / template).read_text(encoding="utf-8")
    return re.sub(r"@([A-Z]+)@", lambda m: values.get(m[1], m[0]), text)


def readme(manifest: Manifest) -> str:
    example = {
        "data": {alias: {"files": [f"/path/to/{alias}.parquet"]} for alias in manifest.data},
        "output": "out",
    }
    if manifest.language == "sql":
        commands = ["pip install duckdb", f"python run.py {shlex.quote(manifest.query)}"]
    else:
        commands = [shlex.join(c) for c in (manifest.build, manifest.run) if c]
        if manifest.language == "python":
            commands.insert(0, "pip install polars")
    return _fill(
        "README.md.in",
        {
            "NAME": manifest.name,
            "LANGUAGE": manifests.NAMES[manifest.language] if manifest.language != "other" else "",
            "EXAMPLE": json.dumps(example, indent=2),
            "COMMANDS": "\n".join(commands),
        },
    ).replace("A  program.", "A program.")


def files(manifest: Manifest, folder: str, ordered: bool) -> dict[str, str]:
    """Every file of a new program, by its path inside the program's folder."""
    alias = next(iter(manifest.data), "data")
    made = {FILE: manifests.render(manifest), "README.md": readme(manifest), ".gitignore": _IGNORED}
    if manifest.language == "rust":
        package = package_name(folder)
        made["Cargo.toml"] = _fill("rust/Cargo.toml.in", {"PACKAGE": package})
        made["Cargo.lock"] = lock_file(package)
        made["src/main.rs"] = _fill("rust/main.rs.in", {"DATA": alias})
    elif manifest.language == "sql":
        order = "ORDER BY event_time " if ordered else ""
        made[manifest.query] = _fill("sql/query.sql.in", {"DATA": alias, "ORDER": order})
        made["run.py"] = SQL_RUNNER.read_text(encoding="utf-8")
    elif manifest.language == "python":
        made["main.py"] = _fill("python/main.py.in", {"DATA": alias})
    return made


def plan(
    language: Language,
    name: str,
    data: dict[str, str],
    *,
    build: str = "",
    run: str = "",
) -> Manifest:
    folder = folder_name(name)
    values: dict[str, object] = {"version": 1, "name": name.strip(), "language": language}
    values["data"] = data
    if language == "rust":
        values["build"] = ["cargo", "build", "--release", "--locked"]
        values["run"] = [f"target/release/{package_name(folder)}"]
    elif language == "sql":
        values["query"] = "query.sql"
    elif language == "python":
        values["run"] = ["python", "main.py"]
    else:
        values["build"] = command(build)
        values["run"] = command(run)
        if not values["run"]:
            raise FinThesisError("Write the command that runs the program.")
    if language != "other" and not data:
        raise FinThesisError("Choose the data the program reads.")
    try:
        return Manifest.model_validate(values)
    except ValueError as error:
        raise FinThesisError("Check the name and the data.") from error


def _code_folder(project: projects.Project) -> Path:
    base = project.directory / "code"
    if base.is_symlink():
        raise FinThesisError("The project's code folder is a link.")
    base.mkdir(exist_ok=True)
    return base


def create(project: projects.Project, manifest: Manifest, *, ordered: bool = True) -> str:
    """Make ``code/<name>`` and return the program's id. An existing folder stays."""
    if imported.record(project) is None and not project.directory.is_dir():
        raise FinThesisError("The project is gone.")
    name = folder_name(manifest.name)
    folder = _code_folder(project) / name
    try:
        folder.mkdir()
    except FileExistsError:
        raise FinThesisError(f"code/{name} is already there. Choose another name.") from None
    for relative, text in files(manifest, name, ordered).items():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as stream:
            stream.write(text)
    return f"code/{name}"


def adopt(project: projects.Project, offer: manifests.Offer, data: dict[str, str]) -> None:
    """Add finthesis.toml to a folder that is already a program. Nothing else changes."""
    name = offer.folder.name[:80]
    values: dict[str, object] = {
        "version": 1,
        "name": name,
        "language": offer.language,
        "data": data,
    }
    if offer.language == "sql":
        values["query"] = offer.query
    else:
        locked = ["--locked"] if (offer.folder / "Cargo.lock").is_file() else []
        values["build"] = ["cargo", "build", "--release", *locked]
        binary = _binary(offer.folder)
        values["run"] = (
            [f"target/release/{binary}"] if binary else ["cargo", "run", "--release", *locked]
        )
    text = manifests.render(Manifest.model_validate(values))
    try:
        with (offer.folder / FILE).open("x", encoding="utf-8") as stream:
            stream.write(text)
    except FileExistsError:
        raise FinThesisError(f"{FILE} is already there.") from None


def _binary(folder: Path) -> str:
    """The name of the program Cargo builds, when it is certain."""
    import tomllib

    with suppress(OSError, ValueError, KeyError, TypeError):
        cargo = tomllib.loads((folder / "Cargo.toml").read_text(encoding="utf-8"))
        name = str(cargo["package"]["name"])
        plain = "bin" not in cargo and not os.path.isdir(folder / "src/bin")
        if plain and (folder / "src/main.rs").is_file() and re.fullmatch(r"[\w-]+", name):
            return name
    return ""
