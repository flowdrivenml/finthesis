"""Static template checks and rebinding of FinThesis-owned notebook cells."""

import ast
import json
import math
import re
import sys
from collections import Counter
from collections.abc import Collection
from pprint import pformat
from string import Template
from typing import cast

from forge.lab import editors, reactive
from forge.shared.errors import FinThesisError
from forge.shared.presentation.redaction import sensitive_field
from forge.shared.templates import Parameter, Scalar

# A review aid, never a promise that imported code is safe to run or share.
_PRIVATE = re.compile(
    r"""(?ix)(?:password|secret|token|authorization|api[_-]?key)\b['"]?\s*[:=]\s*['"]?\S+"""
    r"|https?://[^/\s]+:[^/\s]+@|[?&#](?:key|token|signature)=|-----BEGIN\s[\w\s]*PRIVATE\sKEY"
    r"|(?:ghp_|github_pat_|sk-)[a-zA-Z0-9_-]{20,}|Bearer\s+\S+"
)
_MACHINE = re.compile(r"""(?i)(?:^|['"\s])(?:/[a-z0-9_.-]+/|[a-z]:[\\/]|file://)""")
_PROJECT = "__finthesis_project__"


def check_text(text: str) -> None:
    if _PRIVATE.search(text):
        raise FinThesisError("Possible credential found. Remove it before creating a template.")
    if _MACHINE.search(text):
        raise FinThesisError("Replace machine-specific absolute paths before creating a template.")


def private_spans(text: str) -> list[tuple[bool, int, int]]:
    """Where ``check_text`` would refuse, as (is it a credential, start, end)."""
    return [(True, *found.span()) for found in _PRIVATE.finditer(text)] + [
        (False, *found.span()) for found in _MACHINE.finditer(text)
    ]


def imports(text: str) -> list[str]:
    """Collect import roots as hints. Imports are never evaluated or installed."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        # Jupyter cells may use magics.
        return []
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    return sorted(names - sys.stdlib_module_names)


def _same_cell(node: ast.AST, code: str) -> bool:
    return ast.dump(node) == ast.dump(ast.parse(code).body[0])


def _setup(project: str) -> str:
    return Template(reactive.UNBOUND).substitute(project=repr(project))


def _literal(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _assignment(node: ast.stmt, name: str) -> bool:
    return (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == name
    )


def native(source: bytes, *, rebind: bool = False) -> str:
    """Replace only generated setup cells. Refuse ambiguous edits to those cells."""
    try:
        if not editors.marimo_source(source):
            raise FinThesisError("Choose a native marimo app with at least one notebook cell.")
        return _rewrite(source.decode(), _PROJECT, "", "", {}, None, rebind)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise FinThesisError("Invalid marimo notebook source.") from exc


def render(
    source: bytes,
    project: str,
    reference: str,
    fingerprint: str,
    parameters: dict[str, Scalar],
    selection: str | None,
    *,
    bound: Collection[str] = (),
) -> str:
    return _rewrite(
        native(source), project, reference, fingerprint, parameters, selection, False, bound
    )


def _rewrite(
    source: str,
    project: str,
    reference: str,
    fingerprint: str,
    parameters: dict[str, Scalar],
    selection: str | None,
    rebind: bool,
    literal_names: Collection[str] = (),
) -> str:
    # Preserve user comments and spelling outside the generated setup.
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    changes: list[tuple[int, int, str]] = []
    bound = (
        Template(reactive.BOUND).substitute(
            selection=reactive.selection_literal(selection, indent=8)
        )
        if selection
        else _setup(project)
    )
    setup = False
    metadata = False
    for cell in tree.body:
        if not isinstance(cell, ast.FunctionDef | ast.AsyncFunctionDef) or not cell.decorator_list:
            continue
        for stmt in cell.body:
            if _assignment(stmt, "provenance") and isinstance(stmt, ast.Assign):
                if not isinstance(stmt.value, ast.Dict):
                    continue
                keys = {_literal(k) for k in stmt.value.keys if k is not None}
                if keys != {"project", "template", "fingerprint", "parameters"}:
                    continue
                old = cast(dict[str, object], ast.literal_eval(stmt.value))
                params = (
                    old["parameters"] if project == _PROJECT else (parameters or old["parameters"])
                )
                data = dict(
                    project=project, template=reference, fingerprint=fingerprint, parameters=params
                )
                value = pformat(data, width=84, sort_dicts=False).replace("\n", "\n    ")
                changes.append(
                    (
                        stmt.lineno - 1,
                        stmt.end_lineno or stmt.lineno,
                        "    provenance = " + value + "\n",
                    )
                )
                metadata = True
            if not isinstance(stmt, ast.Assign):
                continue
            expr = stmt.value.value if isinstance(stmt.value, ast.Await) else stmt.value
            if not isinstance(expr, ast.Call) or not expr.args:
                continue
            literal = _literal(expr.args[0])
            if not literal:
                continue
            if _assignment(stmt, "research_project") and ast.unparse(expr.func) == "Research.open":
                if not _same_cell(cell, _setup(literal)):
                    raise FinThesisError("Separate custom code from the project setup cell.")
            elif ast.unparse(expr.func) == "_reopen":
                if not rebind:
                    raise FinThesisError("Replace the reviewed data binding before publishing.")
                expected = Template(reactive.BOUND).substitute(selection=repr(literal))
                if not _same_cell(cell, expected):
                    raise FinThesisError("Separate custom code from the reviewed data cell.")
            else:
                continue
            if setup:
                raise FinThesisError("Choose a notebook with a single input setup cell.")
            setup = True
            changes.append(
                (cell.decorator_list[0].lineno - 1, cell.end_lineno or cell.lineno, bound)
            )
    if project != _PROJECT:
        inserts: list[str] = []
        if not setup and selection:
            if any(
                isinstance(n, ast.Name)
                and n.id in ("research_inputs", "research_project")
                and isinstance(n.ctx, ast.Store)
                for n in ast.walk(tree)
            ):
                raise FinThesisError(
                    "Use free research_inputs and research_project names to bind data."
                )
            inserts.append(bound)
        assignments = {k: v for k, v in parameters.items() if k not in literal_names}
        if assignments and not metadata:
            assignment = "\n".join(f"    {k} = {v!r}" for k, v in assignments.items())
            inserts.append(
                "@app.cell\ndef _():\n"
                + assignment
                + "\n    return ("
                + ", ".join(assignments)
                + ",)\n"
            )
        if inserts:
            last = tree.body[-1]
            at = last.lineno - 1 if isinstance(last, ast.If) else len(lines)
            changes.append((at, at, "\n\n" + "\n\n".join(inserts) + "\n\n"))
    for start, end, replacement in sorted(changes, reverse=True):
        lines[start:end] = [replacement]
    result = "".join(lines)
    if project == _PROJECT and "forge.lab.handoff import reopen" in result:
        raise FinThesisError("Move custom dataset bindings into a reviewed setup cell.")
    ast.parse(result)
    return result


def literals(source: str, *, native: bool) -> list[tuple[str, Scalar, ast.Constant]]:
    """Only direct one-line scalar assignments, never arbitrary expressions."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    nodes = tree.body
    if native:
        nodes = [
            stmt
            for fn in tree.body
            if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef)
            and any(ast.unparse(dec).split("(")[0] == "app.cell" for dec in fn.decorator_list)
            for stmt in fn.body
        ]
    results: list[tuple[str, Scalar, ast.Constant]] = []
    for node in nodes:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target, value = node.targets[0], node.value
        if not isinstance(target, ast.Name) or not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_]{0,63}", target.id
        ):
            continue
        if (
            not isinstance(value, ast.Constant)
            or value.end_lineno != value.lineno
            or not isinstance(value.value, (str, int, float))
        ):
            continue
        if (type(value.value) is int and abs(value.value) >= 2**53) or (
            isinstance(value.value, str) and len(value.value) > 256
        ):
            continue
        results.append((target.id, value.value, value))
    return results


def candidates(source: str, *, native: bool) -> dict[str, Parameter]:
    entries = (
        literals(source, native=True)
        if native
        else [
            entry
            for cell in json.loads(source)["cells"]
            if cell["cell_type"] == "code"
            for entry in literals("".join(cell["source"]), native=False)
        ]
    )
    values: dict[str, Parameter] = {}
    names = Counter(key for key, _, _ in entries)
    for name, value, _ in entries:
        if (
            names[name] == 1
            and not sensitive_field(name)
            and (not isinstance(value, float) or math.isfinite(value))
        ):
            kind = (
                "boolean"
                if isinstance(value, bool)
                else "integer"
                if isinstance(value, int)
                else "float"
                if isinstance(value, float)
                else "string"
            )
            values[name] = Parameter(type=kind, default=value, bind_literal=True)
    return values


def apply(source: str, inputs: dict[str, Scalar], *, native: bool) -> str:
    if not inputs:
        return source
    options = candidates(source, native=native)
    if inputs.keys() - options.keys():
        raise FinThesisError("Expected one literal assignment per selected parameter.")

    def replace(text: str) -> str:
        lines = text.encode().splitlines(keepends=True)
        for key, _, node in reversed(literals(text, native=native)):
            if key in inputs:
                line = lines[node.lineno - 1]
                lines[node.lineno - 1] = (
                    line[: node.col_offset]
                    + repr(inputs[key]).encode()
                    + line[node.end_col_offset :]
                )
        return b"".join(lines).decode()

    if native:
        return replace(source)
    data = json.loads(source)
    for cell in data["cells"]:
        if cell["cell_type"] == "code":
            cell["source"] = replace("".join(cell["source"]))
    return json.dumps(data)
