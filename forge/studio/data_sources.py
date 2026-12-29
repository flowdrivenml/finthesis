"""The one list of data sources, and the notebooks for OpenBB and CCXT.

``data_sources.json`` is read by this module and by the Studio pages, so a new
source is one entry there. A data type says ``works`` only when the historical
downloader accepts it; a test compares the two.
"""

import ast
import json
import os
from contextlib import ExitStack, suppress
from functools import lru_cache
from pathlib import Path
from typing import Literal, cast
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.instruments import store
from forge.lab import environments as env
from forge.lab import projects
from forge.lab.editors import Editor
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths
from forge.shared.switched_off import is_off
from forge.startup.context import ApplicationContext

FILE = Path(__file__).with_name("data_sources.json")
IMPORT = "from openbb import obb"
# CCXT's rate limiter multiplies by the request cost, so that one number is
# turned back into a float after asking for text prices.
CCXT = """import ccxt

exchange = ccxt.{exchange}({{"enableRateLimit": True}})
exchange.number = str  # keep prices exactly as the exchange sent them
cost = exchange.calculate_rate_limiter_cost
exchange.calculate_rate_limiter_cost = lambda *args: float(cost(*args))
bars = exchange.fetch_ohlcv("{symbol}", "1m", limit=1000)"""

# OpenBB 5 has Yahoo's calls under obb.yfinance; earlier versions name it as a
# provider. When Yahoo has nothing, that is written down for the Instruments page.
_OPENBB = """from datetime import date
from pathlib import Path

from openbb import obb
from openbb_core.provider.utils.errors import EmptyDataError

# This data comes from Yahoo. It is meant for personal use: check its terms.
symbol = {symbol!r}
try:
    if hasattr(obb, "yfinance"):
        answer = obb.yfinance.{path}(symbol)
    else:
        answer = obb.{path}(symbol, provider="yfinance")
    prices = answer.to_df()
except EmptyDataError:
    with Path({log!r}).open("a") as log:
        log.write(f"{{date.today().isoformat()}} {call} {{symbol}}\\n")
    raise
prices"""
_OPENBB_PATHS = {
    "equity": "equity.price.historical",
    "etf": "etf.historical",
    "index": "index.price.historical",
    "currency": "currency.price.historical",
}

type Library = Literal["openbb", "ccxt"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DataType(Strict):
    name: str
    about: str


class Offered(Strict):
    type: str
    status: Literal["works", "later"]
    # Downloaded by finthesis-adapters, or on the source's own Get data page,
    # instead of the historical downloader.
    via: Literal["adapter", "get-data"] | None = None


class Pair(Strict):
    id: str = Field(pattern=r"^[a-z0-9]+$")
    symbol: str = Field(pattern=r"^[A-Z0-9/:]+$")


class Source(Strict):
    id: str = Field(pattern=r"^[a-z0-9]+$")
    name: str
    about: str
    website: str = Field(pattern=r"^https://")
    terms: str
    access: Literal["free", "key", "paid"]
    tag: Literal["", "Later", "Paid"]
    data: list[Offered]
    ccxt: Pair | None = None


class Provider(Strict):
    name: str
    about: str
    website: str = Field(pattern=r"^https://")
    key: Literal["Free", "Free key needed", "Token optional"]


class Group(Strict):
    name: str
    sources: list[Provider]


class Capability(Strict):
    name: str
    about: str
    reach: str


class Exchange(Pair):
    name: str
    about: str
    website: str = Field(pattern=r"^https://")


class Ccxt(Strict):
    can: list[Capability]
    exchanges: list[Exchange]


class Catalogue(Strict):
    types: dict[str, DataType]
    sources: list[Source]
    openbb: list[Group]
    ccxt: Ccxt


@lru_cache(maxsize=1)
def _catalogue() -> Catalogue:
    return Catalogue.model_validate_json(FILE.read_bytes())


def catalogue() -> Catalogue:
    """The list, without what is switched off."""
    found = _catalogue()
    groups = [
        group.model_copy(update={"sources": [s for s in group.sources if not is_off(s.name)]})
        for group in found.openbb
    ]
    exchanges = [e for e in found.ccxt.exchanges if not is_off(e.id)]
    return found.model_copy(
        update={
            "sources": [s for s in found.sources if not is_off(s.id)],
            "openbb": groups,
            "ccxt": found.ccxt.model_copy(update={"exchanges": exchanges}),
        }
    )


class LibraryNotebook(Strict):
    project: UUID
    name: str = Field(min_length=1, max_length=64)
    editor: Editor = "marimo"
    environment: str = Field(min_length=1, max_length=36)
    exchange: str = Field(default="kucoin", pattern=r"^[a-z0-9]+$")
    # OpenBB only: the price history to start the notebook with.
    call: Literal["equity", "etf", "index", "currency"] | None = None
    # Nothing that could end the text it is written into.
    symbol: str = Field(default="", pattern=r"^[A-Za-z0-9.^=&-]{0,32}$")


class LibraryStarted(BaseModel):
    notebook: str


class Exchanges(BaseModel):
    exchanges: list[str]


class CcxtEnvironment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment: str = Field(min_length=1, max_length=36)


def ccxt_exchanges(paths: ProjectPaths, environment: str) -> list[str]:
    """``ccxt.exchanges`` of that environment, read from its file, not imported."""
    with env.lease(paths, environment) as (python, _):
        for file in python.parent.parent.glob("lib/python*/site-packages/ccxt/__init__.py"):
            for node in ast.parse(file.read_bytes()).body:
                if isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == "exchanges"
                    for target in node.targets
                ):
                    value: object = ast.literal_eval(node.value)
                    if isinstance(value, list):
                        names = [str(item) for item in cast(list[object], value)]
                        return [name for name in names if not is_off(name)]
    return []


def no_data_file(data_root: Path) -> Path:
    """What the notebooks found nothing for: a date, a call and a symbol a line."""
    return store.folder(data_root) / "lists" / "no-data.txt"


def openbb_code(paths: ProjectPaths, call: str, symbol: str) -> str:
    log = no_data_file(paths.data_root)
    log.parent.mkdir(parents=True, exist_ok=True)
    return _OPENBB.format(symbol=symbol, path=_OPENBB_PATHS[call], call=call, log=str(log))


def _code(paths: ProjectPaths, library: Library, body: LibraryNotebook) -> str:
    if library == "openbb":
        if body.call is None or not body.symbol:
            return IMPORT
        return openbb_code(paths, body.call, body.symbol)
    value = catalogue()
    symbols = {item.id: item.symbol for item in value.ccxt.exchanges}
    symbols |= {s.ccxt.id: s.ccxt.symbol for s in value.sources if s.ccxt}
    # Only a name CCXT itself lists may become part of the code.
    if body.exchange not in symbols and body.exchange not in ccxt_exchanges(
        paths, body.environment
    ):
        raise FinThesisError("CCXT does not list that exchange.")
    return CCXT.format(exchange=body.exchange, symbol=symbols.get(body.exchange, "BTC/USDT"))


def _content(editor: Editor, code: str, names: str) -> str:
    if editor == "marimo":
        body = "".join(f"    {line}\n" if line else "\n" for line in code.splitlines())
        return (
            "import marimo\n\napp = marimo.App()\n\n\n"
            f"@app.cell\ndef _():\n{body}\n    return ({names})\n\n\n"
            'if __name__ == "__main__":\n    app.run()\n'
        )
    cell: dict[str, object] = {
        "id": "source",
        "cell_type": "code",
        "metadata": {},
        "source": code,
        "execution_count": None,
        "outputs": [],
    }
    notebook: dict[str, object] = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
        "cells": [cell],
    }
    return json.dumps(notebook, indent=2) + "\n"


def create(context: ApplicationContext, library: Library, body: LibraryNotebook) -> str:
    """A new notebook in the environment that has the library."""
    paths = context.paths
    projects.validate_name(body.name)
    project = projects.resolve(paths, str(body.project))
    installed = {p.name.lower() for p in env.details(paths, body.environment).packages}
    if library not in installed:
        label = "OpenBB" if library == "openbb" else "CCXT"
        raise FinThesisError(f"Install {label} in that environment first.")
    code = _code(paths, library, body)
    names = "obb," if library == "openbb" else "bars, exchange"
    if library == "openbb" and body.call and body.symbol:
        names = "obb, prices, symbol"
    name = body.name + (".py" if body.editor == "marimo" else ".ipynb")
    with ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        with suppress(FileExistsError):
            os.mkdir("notebooks", dir_fd=folder)
        inside = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        stack.callback(os.close, inside)
        try:
            projects.publish_exclusive(inside, name, _content(body.editor, code, names))
        except FileExistsError:
            raise FinThesisError("A notebook with this name already exists.") from None
    env.assign(paths, project, body.environment, name)
    return name


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/data-sources")

    @api.post("/{library}/notebook")
    def notebook(library: Library, body: LibraryNotebook) -> LibraryStarted:
        try:
            with WorkspaceOwnership(context.paths):
                return LibraryStarted(notebook=create(context, library, body))
        except FinThesisError as error:
            raise HTTPException(409, str(error)) from None

    @api.post("/ccxt/environment")
    def remember(body: CcxtEnvironment) -> CcxtEnvironment:
        """The environment whose CCXT the Instruments list uses."""
        store.choose(context.paths.data_root, environment=body.environment)
        return body

    @api.get("/ccxt/exchanges")
    def exchanges(environment: str) -> Exchanges:
        try:
            return Exchanges(exchanges=ccxt_exchanges(context.paths, environment))
        except (FinThesisError, OSError, SyntaxError, ValueError) as error:
            raise HTTPException(409, "Cannot read CCXT in that environment.") from error

    return api
