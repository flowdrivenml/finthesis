"""What is the person's own on the Instruments page: bookmarks, and what there is data of.

Read once for the page, not for each row, and from this computer alone.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.datastore.store import Store
from forge.instruments import finance_database, markets
from forge.instruments.bookmarks import Bookmarks, Key
from forge.instruments.browse import Saved
from forge.startup.context import ApplicationContext
from forge.studio import holdings
from forge.studio.my_rows import Reader

# Which of the list to show: all of it, the bookmarks, or what there is data of.
type Only = Literal["", "saved", "mine"]
SHARES = ("stocks", "etfs")


class MineKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # An exchange, or one of the other lists such as "stocks".
    exchange: str = Field(min_length=1, max_length=64)
    section: str = Field(default="", max_length=64)
    symbol: str = Field(min_length=1, max_length=100)


class MineSaved(MineKey):
    name: str
    # Whether the newest list no longer has it, or says it is delisted or expired.
    gone: bool = False
    listed: bool = True


class MineChange(MineKey):
    saved: bool


class MineOnPage(BaseModel):
    saved: list[MineSaved]
    here: list[MineKey]


class Mine:
    def __init__(
        self, context: ApplicationContext, crypto: Saved, shares: markets.Saved | None = None
    ) -> None:
        self.root = context.paths.data_root
        self.crypto = crypto
        self.shares = shares or markets.Saved(self.root)
        self.bookmarks = Bookmarks(self.root, testing=context.testing)
        self.reader = Reader(lambda: Store(context.paths, testing=context.testing))

    def _listed(self, market: str) -> bool:
        return finance_database.path_of(self.root, market).exists()

    def here(self) -> set[Key]:
        index = holdings.Index.of(self.reader)
        found = holdings.crypto_keys(index, self.crypto.snapshot().rows)
        for market in SHARES:
            if self._listed(market):
                rows = self.shares.snapshot(market).rows
                found |= holdings.share_keys(index, market, rows)
        return found

    def only(self, only: Only, market: str = "") -> frozenset[Key] | None:
        """The instruments a view is limited to, for one list or for the crypto one."""
        if not only:
            return None
        keys = self.here() if only == "mine" else self.bookmarks.every()
        others = tuple(markets.FILTERS)
        return frozenset(
            key for key in keys if (key[0] == market if market else key[0] not in others)
        )

    def _row(self, key: Key) -> dict[str, object] | None:
        exchange, section, symbol = key
        if exchange not in markets.FILTERS:
            return self.crypto.snapshot().find(exchange, section, symbol)
        if section or not self._listed(exchange):
            return None
        return self.shares.snapshot(exchange).row(symbol)

    def saved(self) -> list[MineSaved]:
        found: list[MineSaved] = []
        for key, name in self.bookmarks.every().items():
            row = self._row(key)
            gone = row is None or row["status"] in ("delisted", "expired", "removed")
            exchange, section, symbol = key
            found.append(
                MineSaved(
                    exchange=exchange,
                    section=section,
                    symbol=symbol,
                    name=name,
                    gone=gone,
                    listed=row is not None,
                )
            )
        return found

    def change(self, body: MineChange) -> list[MineSaved]:
        key = (body.exchange, body.section, body.symbol)
        name: str | None = None
        if body.saved:
            row = self._row(key)
            if row is None:
                raise ValueError(f"{body.symbol} is no longer in the list.")
            name = str(row["name"] or body.symbol)
        self.bookmarks.change(key, name)
        return self.saved()


def router(mine: Mine) -> APIRouter:
    api = APIRouter()

    @api.get("/mine")
    def everything() -> MineOnPage:
        here = [
            MineKey(exchange=exchange, section=section, symbol=symbol)
            for exchange, section, symbol in sorted(mine.here())
        ]
        return MineOnPage(saved=mine.saved(), here=here)

    @api.post("/saved")
    def change(body: MineChange) -> list[MineSaved]:
        try:
            return mine.change(body)
        except (ValueError, OSError) as error:
            raise HTTPException(409, str(error)) from None

    return api
