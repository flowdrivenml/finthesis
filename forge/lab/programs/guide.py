"""A short guide for coding agents, added to a project only after a yes.

One marked part in ``AGENTS.md``, and a pointer to it in ``CLAUDE.md``. Removing
takes out exactly what was added. It names data by id and describes columns; it
holds no keys, no paths of this computer and no rows.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from forge.datastore.formats import formats
from forge.datastore.store import Store, StoreError
from forge.getdata import use
from forge.lab import projects
from forge.shared.errors import FinThesisError

from . import data, manifest

_END = "<!-- finthesis:guide end -->\n"
_PART = re.compile(
    r"<!-- finthesis:guide start sep=([012]) new=([01]) -->\n.*?<!-- finthesis:guide end -->\n",
    re.S,
)
_POINTER = "@AGENTS.md\n"
# What a canonical column means. The formats file gives names and types.
MEANINGS = {
    "market": "which market the row belongs to",
    "event_time": "when it happened, UTC, nanoseconds; for bars, the start of the bar",
    "receive_time": "when it was received; empty if the source does not say",
    "interval": "length of the bar: 1m, 1h, 1d",
    "open": "first price of the bar",
    "high": "highest price of the bar",
    "low": "lowest price of the bar",
    "close": "last price of the bar",
    "volume": "amount traded, in volume_unit",
    "volume_unit": "base, quote, contracts or shares",
    "trade_count": "number of trades",
    "trade_id": "the source's id of the trade",
    "side": "buy or sell (depth and orders: bid or ask)",
    "price": "price",
    "size": "amount, in size_unit",
    "size_unit": "base, quote or contracts",
    "kind": "what sort of row it is",
    "rate": "funding rate; 0.0001 means 0.01 percent",
    "interval_hours": "hours between funding payments",
    "funding_time": "when funding is paid",
    "bid_price": "best price to sell at",
    "bid_size": "amount at the bid",
    "ask_price": "best price to buy at",
    "ask_size": "amount at the ask",
}


@dataclass(frozen=True)
class Change:
    file: str
    # "create", "add" or "update".
    action: str
    # Exactly the text that will be in the marked part.
    text: str
    new_content: str


def _datasets(project: projects.Project, store: Store) -> list[str]:
    found: dict[str, None] = {}
    for program in manifest.discover(project)[0]:
        if program.manifest:
            found.update(dict.fromkeys(program.manifest.data.values()))
    known = {data.split(identity)[0] for identity in found}
    found.update(dict.fromkeys(name for name in use.listed(project) if name not in known))
    return list(found)


def shared_rules(project: projects.Project, store: Store) -> list[str]:
    """Data whose source has rules about sharing it."""
    named: list[str] = []
    for identity in _datasets(project, store):
        name, kind = data.split(identity)
        try:
            dataset = store.load(name, kind)
        except StoreError:
            continue
        if dataset.terms or dataset.source == "alpaca":
            named.append(identity)
    return named


def text(project: projects.Project, store: Store) -> str:
    lines = [
        "## This project in FinThesis",
        "",
        "Data is only for reading. Never change, move or delete a data file, and",
        "never copy data rows or keys into code, notes or messages.",
        "",
        "### Data",
        "",
    ]
    for identity in _datasets(project, store):
        name, kind = data.split(identity)
        try:
            dataset = store.load(name, kind)
        except StoreError:
            lines.append(f"- `{identity}`: not on this computer now.")
            continue
        lines.append(f"- `{identity}` ({dataset.type}, {dataset.kind})")
        spec = formats().get(dataset.type) if dataset.kind == "canonical" else None
        if not spec:
            lines.append("  - The source's original files; the columns are its own.")
            continue
        columns = {"market": "text", "event_time": "time", "receive_time": "time?"}
        for column, type_ in (columns | dict(spec.columns)).items():
            meaning = MEANINGS.get(column)
            lines.append(
                f"  - `{column}` ({type_.rstrip('?')}{', may be empty' if '?' in type_ else ''})"
                + (f": {meaning}" if meaning else "")
            )
    programs = [p for p in manifest.discover(project)[0] if p.manifest]
    lines += ["", "### Programs", ""]
    for program in programs:
        item = program.manifest
        assert item
        lines.append(
            f"- {program.name} ({manifest.NAMES[item.language]}), in `{program.id}`: "
            f'run with `ft run "{program.name}"`.'
        )
    if not programs:
        lines.append("- None yet. Studio's New code makes one.")
    lines += [
        "",
        "A program is a folder with a `finthesis.toml`. It reads the JSON file named by",
        "`FINTHESIS_RUN_FILE` (data files and the result folder), writes a Parquet, CSV",
        "or JSON result there, and ends with 0. `ft run --json` prints the kept record.",
        "",
        "### Comparing",
        "",
        "To check that two versions give the same answer, run both, then use Compare in",
        "Studio. A notebook saves its result with",
        '`from forge.datastore import save_result; save_result(frame, "name")`.',
    ]
    return "\n".join(lines) + "\n"


def _read(folder: Path, name: str) -> str | None:
    file = folder / name
    if file.is_symlink() and not file.resolve().is_relative_to(folder.resolve()):
        raise FinThesisError(f"{name} is a link that leaves the project, so it is left alone.")
    if not file.exists():
        return None
    if file.stat().st_size > 1024**2:
        raise FinThesisError(f"{name} is too large to change.")
    return file.read_bytes().decode("utf-8")


def _with_part(before: str | None, body: str) -> str:
    content = before or ""
    if old := _PART.search(content):
        part = f"<!-- finthesis:guide start sep={old[1]} new={old[2]} -->\n{body}{_END}"
        return content[: old.start()] + part + content[old.end() :]
    separator = 0 if not content else 1 if content.endswith("\n") else 2
    part = f"<!-- finthesis:guide start sep={separator} new={int(before is None)} -->\n"
    return content + "\n" * separator + part + body + _END


def plan(project: projects.Project, store: Store) -> list[Change]:
    folder = project.directory
    agents, claude = _read(folder, "AGENTS.md"), _read(folder, "CLAUDE.md")
    wanted = [("AGENTS.md", agents, text(project, store))]
    same = (folder / "CLAUDE.md").exists() and (folder / "AGENTS.md").exists()
    same = same and (folder / "CLAUDE.md").samefile(folder / "AGENTS.md")
    imports = claude is not None and "@AGENTS.md" in _PART.sub("", claude)
    if not same and not imports:
        wanted.append(("CLAUDE.md", claude, _POINTER))
    changes: list[Change] = []
    for name, before, body in wanted:
        after = _with_part(before, body)
        if after != before:
            action = "create" if before is None else "update" if _PART.search(before) else "add"
            changes.append(Change(name, action, body, after))
    return changes


def digest(changes: list[Change]) -> str:
    joined = "\0".join(c.file + "\0" + c.new_content for c in changes)
    return hashlib.sha256(joined.encode()).hexdigest()


def present(project: projects.Project) -> list[str]:
    return [
        name
        for name in ("AGENTS.md", "CLAUDE.md")
        if _PART.search(_read(project.directory, name) or "")
    ]


def apply(project: projects.Project, store: Store, agreed: str) -> None:
    """Write exactly what was shown."""
    changes = plan(project, store)
    if digest(changes) != agreed:
        raise FinThesisError("The files changed since you read the text. Look at it again.")
    for change in changes:
        (project.directory / change.file).write_bytes(change.new_content.encode("utf-8"))


def remove(project: projects.Project) -> None:
    for name in present(project):
        file = project.directory / name
        content = _read(project.directory, name) or ""
        found = _PART.search(content)
        assert found
        separator = int(found[1])
        start = found.start()
        if content[:start].endswith("\n" * separator):
            start -= separator
        left = content[:start] + content[found.end() :]
        if found[2] == "1" and not left.strip():
            file.unlink()
        else:
            file.write_bytes(left.encode("utf-8"))
