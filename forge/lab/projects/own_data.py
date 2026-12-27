"""Which data files an imported notebook reads, and which of yours could stand in.

The notebook is parsed as text. A suggestion says what matches and what differs;
it never claims that results will be the same.
"""

import ast
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath

from pydantic import BaseModel

from . import preview

_DATA = r"\.(csv|tsv|parquet|pq|feather|arrow|jsonl?|ndjson|xlsx?|h5|hdf5|pkl|pickle|npy|npz)"
_FILE = re.compile(_DATA + r"(\.gz|\.zip)?$", re.I)
_READERS = re.compile(r"^(read|scan|load|from)_?\w*|^open$|^loadtxt$|^genfromtxt$")
_DOWNLOADERS = {"yfinance", "pandas_datareader", "ccxt", "requests", "httpx", "kagglehub"}
_KINDS = {
    "trade": r"trade|tick|aggtrade",
    "bar": r"ohlc|candle|kline|bars?\b|daily|hourly|prices?|[_-](1|5|15|30)m\b|[_-](1|4)h\b|[_-]1d\b",
    "depth": r"depth|order[_-]?book|\bbook|l2",
    "funding": r"funding",
}
# Column names that usually mean the same thing.
_SAME = (
    {"time", "timestamp", "date", "datetime", "ts", "event_time", "open_time", "exchange_time"},
    {"price", "close", "px", "last"},
    {"size", "qty", "quantity", "amount", "volume", "vol"},
    {"symbol", "ticker", "instrument", "pair"},
    {"side", "direction", "taker_side", "aggressor_side"},
)


class DataFile(BaseModel):
    path: str
    found: bool


class Reads(BaseModel):
    files: list[DataFile]
    columns: list[str]
    downloads: list[str]


class Suggestion(BaseModel):
    name: str
    type: str
    start: str | None
    end: str | None
    why: list[str]
    differs: list[str]


@dataclass(frozen=True)
class Candidate:
    name: str
    type: str
    symbols: tuple[tuple[str, str, str], ...]  # symbol, base, quote
    start_ns: int | None
    end_ns: int | None
    columns: tuple[str, ...]


def _literal(node: ast.expr, names: dict[str, str]) -> str | None:
    """A path written out in the code, including `Path("data") / "x.csv"`."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div | ast.Add):
        left, right = _literal(node.left, names), _literal(node.right, names)
        if right is None:
            return None
        if isinstance(node.op, ast.Add):
            return None if left is None else left + right
        return right if left is None else f"{left.rstrip('/')}/{right}"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path":
        parts = [_literal(a, names) for a in node.args]
        return "/".join(p for p in parts if p is not None) if parts and parts[-1] else None
    return None


def _called(node: ast.Call) -> str:
    target = node.func
    return target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")


def reads(cells: Sequence[preview.PreviewCell]) -> tuple[list[str], list[str], list[str]]:
    """(data files read, columns named, packages that download data)."""
    files: dict[str, None] = {}
    written: set[str] = set()
    columns: dict[str, None] = {}
    downloads: set[str] = set()
    names: dict[str, str] = {}
    for cell in cells:
        if cell.kind != "code":
            continue
        source = "\n".join(
            line for line in cell.source.splitlines() if not line.lstrip().startswith(("%", "!"))
        )
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import | ast.ImportFrom):
                modules = (
                    [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else [a.name for a in node.names]
                )
                downloads |= {m.split(".")[0] for m in modules} & _DOWNLOADERS
            elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], _literal(node.value, names)
                if isinstance(target, ast.Name) and value is not None:
                    names[target.id] = value
            elif isinstance(node, ast.Call):
                called = _called(node)
                value = _literal(node.args[0], names) if node.args else None
                if value and _FILE.search(value):
                    if called.startswith(("to_", "write", "save", "sink", "dump")):
                        written.add(value)
                    elif _READERS.match(called):
                        files[value] = None
                if called == "col":
                    for argument in node.args:
                        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                            columns[argument.value] = None
            elif (
                isinstance(node, ast.Subscript)
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
                and len(node.slice.value) < 40
            ):
                columns[node.slice.value] = None
    wanted = [f for f in files if f not in written and "://" not in f]
    remote = any("://" in f for f in files)
    return (
        wanted[:50],
        list(columns)[:80],
        sorted(downloads | ({"a web address"} if remote else set())),
    )


def _plain(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _years(name: str) -> set[int]:
    return {int(y) for y in re.findall(r"(?<!\d)(20[0-4]\d)(?!\d{3}(?!\d))", name)}


def _date(ns: int | None) -> str | None:
    return None if ns is None else datetime.fromtimestamp(ns / 1e9, UTC).date().isoformat()


def _kind(name: str, columns: Sequence[str]) -> str:
    low = name.lower()
    for kind, pattern in _KINDS.items():
        if re.search(pattern, low):
            return kind
    if {"open", "high", "low", "close"} <= {c.lower() for c in columns}:
        return "bar"
    return ""


def _columns(used: Sequence[str], have: Sequence[str]) -> tuple[list[str], list[str]]:
    """(used names you have as they are, names that differ)."""
    lower = {c.lower(): c for c in have}
    same, differs = list[str](), list[str]()
    for column in used:
        low = column.lower()
        if low in lower:
            same.append(lower[low])
            continue
        other = next(
            (lower[o] for group in _SAME if low in group for o in sorted(group) if o in lower), ""
        )
        differs.append(
            f"The code says {column}; yours is {other}." if other else f"No column like {column}."
        )
    return same, differs


def suggest(path: str, used: Sequence[str], candidates: Sequence[Candidate]) -> list[Suggestion]:
    stem = PurePosixPath(path).name
    folded = _plain(path)
    wanted_kind = _kind(stem, used)
    years = _years(stem)
    ranked: list[tuple[int, Suggestion]] = []
    for item in candidates:
        why, differs = list[str](), list[str]()
        score = 0
        market = next((s for s, _, _ in item.symbols if _plain(s) and _plain(s) in folded), "")
        base = next((b for _, b, _ in item.symbols if len(b) > 1 and _plain(b) in folded), "")
        if market:
            score += 6
            why.append(f"Same market: {market}.")
        elif base:
            score += 3
            why.append(f"Same asset: {base}.")
            differs.append("The quote currency or contract may differ.")
        elif item.symbols:
            differs.append("Market: yours is " + ", ".join(s for s, _, _ in item.symbols[:3]) + ".")
        kind = next((k for k, p in _KINDS.items() if re.search(p, item.type.lower())), "")
        if wanted_kind and kind == wanted_kind:
            score += 4
            why.append(f"Same kind of data: {item.type}.")
        elif wanted_kind:
            differs.append(f"Kind: the file looks like {wanted_kind} data; yours is {item.type}.")
        # A market or a kind has to match; dates and columns alone say too little.
        if not score:
            continue
        first, last = _date(item.start_ns), _date(item.end_ns)
        if years and first and last:
            covered = {y for y in years if int(first[:4]) <= y <= int(last[:4])}
            if covered:
                score += 2
                why.append(f"Covers {', '.join(map(str, sorted(covered)))}.")
            if missing := years - covered:
                differs.append(f"Does not cover {', '.join(map(str, sorted(missing)))}.")
        elif first and last:
            differs.append(f"Dates: the file name gives none; yours is {first} to {last}.")
        same, other = _columns(used, item.columns)
        if same:
            score += 1
            why.append("Columns with the same name: " + ", ".join(same[:6]) + ".")
        differs.extend(other[:6])
        ranked.append(
            (
                score,
                Suggestion(
                    name=item.name,
                    type=item.type,
                    start=first,
                    end=last,
                    why=why,
                    differs=differs,
                ),
            )
        )
    return [s for _, s in sorted(ranked, key=lambda r: (-r[0], r[1].name))[:5]]
