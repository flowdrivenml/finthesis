"""Every notebook reader from Get data says which files it read.

A reader may only hand a dataset's folder to ``files_of``, which notes the files,
or to another reader that does. A new source cannot pass by without it.
"""

import ast
from datetime import date
from pathlib import Path

import pytest

from forge.getdata import catalogue, notebook
from forge.getdata.more import SOURCES
from forge.getdata.targets import ALL_NAMES, DataTarget, SourceTarget

DAY = date(2026, 3, 2)
FOLDER = "/the/folder/of/a/dataset"


def _calls(tree: ast.AST) -> list[tuple[str, ast.Call]]:
    return [
        (node.func.id, node)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]


def test_a_reader_opens_files_only_through_files_of() -> None:
    for helper, given in notebook._GIVEN.items():  # pyright: ignore[reportPrivateUsage]
        functions = {f.name: f for f in ast.parse(helper).body if isinstance(f, ast.FunctionDef)}
        noting = {"files_of"}
        for _ in functions:
            noting |= {
                name
                for name, function in functions.items()
                if any(called in noting for called, _ in _calls(function))
            }
        for name, function in functions.items():
            if "folder" not in [a.arg for a in function.args.args]:
                continue
            assert name in noting, f"{name} never calls files_of"
            handed = {
                id(argument)
                for called, call in _calls(function)
                if called in noting
                for argument in call.args
            }
            # Naming the folder in a message reads nothing.
            handed |= {
                id(part.value)
                for part in ast.walk(function)
                if isinstance(part, ast.FormattedValue)
            }
            for node in ast.walk(function):
                if isinstance(node, ast.Name) and node.id == "folder":
                    assert id(node) in handed, f"{name} uses the folder itself"
        assert set(given) <= set(functions)


def _targets() -> list[tuple[DataTarget | SourceTarget, str]]:
    found: list[tuple[DataTarget | SourceTarget, str]] = []
    for name, source in SOURCES.items():
        for choice in source.INFO.data:
            target = SourceTarget(
                source=name,  # pyright: ignore[reportArgumentType]
                venue="binance_futures" if name == "cryptohftdata" else "perp",
                type="perpetual",
                symbol="BTCUSDT",
                base="BTC",
                quote="USDT",
            )
            found.append((target, choice.id))
    for kind in catalogue.load().kinds:
        for offered in kind.sources:
            if offered.id in SOURCES or offered.page or offered.adapter:
                continue
            for kind_of_market in ("spot", "perpetual", "stock"):
                if not getattr(offered, kind_of_market):
                    continue
                target = DataTarget(
                    source=offered.id,  # pyright: ignore[reportArgumentType]
                    type=kind_of_market,  # pyright: ignore[reportArgumentType]
                    category={"spot": "spot", "stock": "stock"}.get(kind_of_market, "linear"),  # pyright: ignore[reportArgumentType]
                    symbol="ABCUSDT",
                )
                for step in offered.intervals or [""]:
                    found.append((target, f"{kind.id}-{step}" if step else kind.id))
    return found


@pytest.mark.usefixtures("deribit_on")
def test_every_sources_cell_hands_its_folder_to_such_a_reader() -> None:
    targets = _targets()
    # A source without a case here would not be checked.
    assert {target.source for target, _ in targets} == set(ALL_NAMES)
    for target, data in targets:
        source = notebook.Source(target, Path(FOLDER), DAY, DAY, data)
        cell = notebook._call(source, 1)  # pyright: ignore[reportPrivateUsage]
        readers = notebook._GIVEN[cell.helper]  # pyright: ignore[reportPrivateUsage]
        for code in (cell.code, cell.call):
            tree = ast.parse(code)
            handed = {
                id(argument)
                for called, call in _calls(tree)
                if called in readers
                for argument in call.args
            }
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and node.value == FOLDER:
                    assert id(node) in handed, (target.source, data, code)
