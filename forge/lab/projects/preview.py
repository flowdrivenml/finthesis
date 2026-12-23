"""Passive notebook previews. Source is parsed, never imported, evaluated or executed."""

import ast
import base64
import binascii
import inspect
import json
import re
import sys
from collections.abc import Iterable
from typing import Any, Literal, cast

from pydantic import BaseModel, Field

from forge.lab.editors import Editor

_CELLS = 500
_CELL_TEXT = 100_000
_OUTPUTS = 20
_OUTPUT_TEXT = 20_000
_IMAGE = 1024 * 1024
_IMAGES = 4 * 1024 * 1024
_ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
_MAGIC = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}

type CellKind = Literal["markdown", "code", "raw", "unknown"]


class PreviewOutput(BaseModel):
    kind: Literal["text", "error", "image", "interactive"]
    text: str = ""
    mime: str = ""
    data: str = ""
    truncated: bool = False


class PreviewCell(BaseModel):
    id: str
    kind: CellKind
    source: str
    title: str = ""
    hidden: bool = False
    dynamic: bool = False
    truncated: bool = False
    execution_count: int | None = None
    outputs: list[PreviewOutput] = Field(default_factory=list[PreviewOutput])


class NotebookPreview(BaseModel):
    editor: Editor
    cells: list[PreviewCell]
    total_cells: int
    diagnostics: list[str]
    source: str


class Imported(BaseModel):
    module: str
    optional: bool = False


def _bounded(text: str, limit: int) -> tuple[str, bool]:
    return (text, False) if len(text) <= limit else (text[:limit], True)


def _cell(index: int, kind: CellKind, source: str, **fields: Any) -> PreviewCell:
    text, truncated = _bounded(source, _CELL_TEXT)
    return PreviewCell(id=f"cell-{index}", kind=kind, source=text, truncated=truncated, **fields)


# marimo


def _app_decorator(node: ast.expr) -> tuple[str, bool] | None:
    """Return (decorator kind, hide_code) for app.cell, app.function and friends."""
    call = node if isinstance(node, ast.Call) else None
    target = call.func if call else node
    if (
        isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == "app"
        and target.attr in {"cell", "function", "class_definition"}
    ):
        hidden = bool(call) and any(
            k.arg == "hide_code" and isinstance(k.value, ast.Constant) and k.value.value is True
            for k in cast(ast.Call, call).keywords
        )
        return target.attr, hidden
    return None


def _generated_return(node: ast.stmt) -> bool:
    """marimo writes `return` or a tuple of exported names at the end of every cell."""
    if not isinstance(node, ast.Return):
        return False
    value = node.value
    return (
        value is None
        or isinstance(value, ast.Constant)
        and value.value is None
        or isinstance(value, ast.Tuple)
        and all(isinstance(item, ast.Name) for item in value.elts)
    )


def _dedent(lines: list[str], indent: int) -> str:
    prefix = " " * indent
    return "\n".join(
        line[indent:] if line.startswith(prefix) else line.lstrip(" ") for line in lines
    ).strip("\n")


def _block(lines: list[str], body: list[ast.stmt], after: int) -> str:
    """Source of an indented block with its comments and without the generated return."""
    indent = body[0].col_offset
    start = body[0].lineno - 1
    while start > 0 and (not lines[start - 1].strip() or lines[start - 1].lstrip().startswith("#")):
        start -= 1
    stop = body[-1].end_lineno or body[-1].lineno
    if _generated_return(body[-1]):
        stop = body[-1].lineno - 1
    else:
        while stop < after and (
            not lines[stop].strip()
            or lines[stop].startswith(" " * indent)
            and lines[stop].lstrip().startswith("#")
        ):
            stop += 1
    return _dedent(lines[start:stop], indent)


def _markdown(body: list[ast.stmt]) -> tuple[str, bool] | None:
    """A cell that only displays mo.md(<literal>) is a document cell."""
    statements = [s for s in body if not _generated_return(s)]
    if len(statements) != 1 or not isinstance(statements[0], ast.Expr):
        return None
    call = statements[0].value
    if not (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "md"
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "mo"
        and len(call.args) == 1
        and not call.keywords
    ):
        return None
    value = call.args[0]
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return _clean_markdown(value.value), False
    if isinstance(value, ast.JoinedStr):
        parts: list[str] = []
        for piece in value.values:
            if isinstance(piece, ast.Constant):
                parts.append(str(piece.value))
            elif isinstance(piece, ast.FormattedValue):
                # Show the expression itself. Its value is unknown without execution.
                parts.append("`{" + ast.unparse(piece.value) + "}`")
        return _clean_markdown("".join(parts)), True
    return None


def _clean_markdown(text: str) -> str:
    return inspect.cleandoc(text).strip()


def _marimo(source: str, diagnostics: list[str]) -> list[PreviewCell]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        diagnostics.append("This file could not be parsed as Python. Read it in the Source tab.")
        return []
    lines = source.splitlines()
    cells: list[PreviewCell] = []
    for position, node in enumerate(tree.body):
        following = tree.body[position + 1] if position + 1 < len(tree.body) else None
        after = following.lineno - 1 if following else len(lines)
        index = len(cells)
        if isinstance(node, ast.With) and any(
            ast.unparse(item.context_expr) == "app.setup" for item in node.items
        ):
            cells.append(_cell(index, "code", _block(lines, node.body, after), title="setup"))
            continue
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        found = next(filter(None, map(_app_decorator, node.decorator_list)), None)
        if found is None:
            continue
        kind, hidden = found
        title = "" if node.name == "_" else node.name
        if kind != "cell" or isinstance(node, ast.ClassDef):
            start = node.lineno - 1
            text = "\n".join(lines[start : node.end_lineno])
            cells.append(_cell(index, "code", text, title=title, hidden=hidden))
            continue
        if not [s for s in node.body if not _generated_return(s)]:
            cells.append(_cell(index, "code", "", title=title, hidden=hidden))
            continue
        markdown = _markdown(node.body)
        if markdown:
            text, dynamic = markdown
            cells.append(
                _cell(index, "markdown", text, title=title, hidden=hidden, dynamic=dynamic)
            )
        else:
            cells.append(
                _cell(index, "code", _block(lines, node.body, after), title=title, hidden=hidden)
            )
    if not cells:
        diagnostics.append("No marimo cells were recognized. Read the file in the Source tab.")
    return cells


# Jupyter


def _join(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(str(item) for item in cast(list[object], value))
    return ""


def _image(mime: str, value: object, budget: list[int]) -> PreviewOutput:
    data = "".join(_join(value).split())
    if len(data) > _IMAGE * 4 // 3 + 4 or len(data) > budget[0]:
        return PreviewOutput(kind="interactive", text="Saved image is too large to preview.")
    try:
        head = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        head = b""
    if not head.startswith(_MAGIC[mime]):
        return PreviewOutput(kind="interactive", text="Saved image could not be verified.")
    budget[0] -= len(data)
    return PreviewOutput(kind="image", mime=mime, data=data)


def _output(raw: object, budget: list[int]) -> PreviewOutput | None:
    if not isinstance(raw, dict):
        return None
    output = cast(dict[str, object], raw)
    kind = output.get("output_type")
    if kind == "stream":
        text, truncated = _bounded(_ANSI.sub("", _join(output.get("text"))), _OUTPUT_TEXT)
        return PreviewOutput(kind="text", text=text, truncated=truncated)
    if kind == "error":
        trace = output.get("traceback")
        joined = (
            "\n".join(map(str, cast(list[object], trace)))
            if isinstance(trace, list)
            else f"{output.get('ename', 'Error')}: {output.get('evalue', '')}"
        )
        text, truncated = _bounded(_ANSI.sub("", joined), _OUTPUT_TEXT)
        return PreviewOutput(kind="error", text=text, truncated=truncated)
    if kind not in ("execute_result", "display_data"):
        return None
    data = output.get("data")
    if not isinstance(data, dict):
        return None
    bundle = cast(dict[str, object], data)
    for mime in _MAGIC:
        if mime in bundle:
            return _image(mime, bundle[mime], budget)
    # HTML, JavaScript, SVG and widgets are never rendered.
    if "text/plain" in bundle:
        text, truncated = _bounded(_join(bundle["text/plain"]), _OUTPUT_TEXT)
        return PreviewOutput(kind="text", text=text, truncated=truncated)
    return PreviewOutput(
        kind="interactive",
        text="This interactive output is available after opening the notebook.",
    )


def _jupyter(source: str, diagnostics: list[str]) -> list[PreviewCell]:
    try:
        document: object = json.loads(source)
        raw = cast(dict[str, object], document)["cells"]
        if not isinstance(raw, list):
            raise ValueError("cells")
    except (ValueError, KeyError, TypeError, RecursionError):
        diagnostics.append("This file is not a readable notebook. Read it in the Source tab.")
        return []
    budget = [_IMAGES]
    cells: list[PreviewCell] = []
    for index, entry in enumerate(cast(list[object], raw)):
        if not isinstance(entry, dict):
            cells.append(_cell(index, "unknown", ""))
            continue
        cell = cast(dict[str, object], entry)
        declared = cell.get("cell_type")
        kind: CellKind = (
            declared if declared in ("markdown", "code", "raw") else "unknown"  # type: ignore[assignment]
        )
        count = cell.get("execution_count")
        outputs = cell.get("outputs")
        shown: list[PreviewOutput] = []
        if isinstance(outputs, list):
            items = cast(list[object], outputs)
            shown = [o for o in (_output(x, budget) for x in items[:_OUTPUTS]) if o]
            if len(items) > _OUTPUTS:
                shown.append(
                    PreviewOutput(kind="interactive", text="More outputs are in the notebook.")
                )
        cells.append(
            _cell(
                index,
                kind,
                _join(cell.get("source")),
                execution_count=count if type(count) is int else None,
                outputs=shown,
            )
        )
        if len(cells) == _CELLS:
            break
    return cells


def parse(source: bytes, editor: Editor) -> NotebookPreview:
    diagnostics: list[str] = []
    try:
        text = source.decode()
    except UnicodeDecodeError:
        text = source.decode(errors="replace")
        diagnostics.append("The file is not valid UTF-8.")
    cells = (_marimo if editor == "marimo" else _jupyter)(text, diagnostics)
    total = len(cells)
    if editor == "jupyter" and total == _CELLS:
        total = len(cast(dict[str, list[object]], json.loads(text))["cells"])
    if total > _CELLS or len(cells) > _CELLS:
        diagnostics.append(f"Showing the first {_CELLS} of {total} cells. Source is complete.")
    if any(c.truncated for c in cells[:_CELLS]):
        diagnostics.append("Very long cells are shortened here. Source is complete.")
    return NotebookPreview(
        editor=editor, cells=cells[:_CELLS], total_cells=total, diagnostics=diagnostics, source=text
    )


def heading(cells: Iterable[PreviewCell]) -> str:
    for cell in cells:
        if cell.kind == "markdown":
            match = re.search(r"^#{1,3}\s+(.+?)\s*#*$", cell.source, re.MULTILINE)
            if match:
                return _plain(match.group(1))[:96]
    return ""


def _plain(text: str) -> str:
    """Markdown markup removed, for one line of card text."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return " ".join(re.sub(r"[`*]|\b_|_\b", "", text).split())


def summary(cells: Iterable[PreviewCell]) -> str:
    """First ordinary paragraph of the notebook's own Markdown."""
    for cell in cells:
        if cell.kind != "markdown":
            continue
        for block in re.split(r"\n\s*\n", cell.source):
            text = block.strip()
            if text and not text.startswith(("#", "```", "|", "-", "*", ">", "!", "<")):
                if plain := _plain(text):
                    return plain[:256]
    return ""


def imports(cells: Iterable[PreviewCell]) -> list[Imported]:
    """Static import roots. Imports inside `try` are marked optional."""
    found: dict[str, bool] = {}

    def visit(node: ast.AST, optional: bool) -> None:
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module.split(".")[0]]
        for name in names:
            found[name] = found.get(name, True) and optional
        for child in ast.iter_child_nodes(node):
            visit(child, optional or isinstance(node, ast.Try))

    for cell in cells:
        if cell.kind != "code":
            continue
        # IPython magics and shell commands are not Python. They are never run.
        code = "\n".join(
            "" if line.lstrip().startswith(("%", "!")) else line
            for line in cell.source.splitlines()
        )
        try:
            visit(ast.parse(code), False)
        except (SyntaxError, ValueError, RecursionError):
            continue
    return [
        Imported(module=name, optional=optional)
        for name, optional in sorted(found.items())
        if name not in sys.stdlib_module_names and name != "__future__"
    ]
