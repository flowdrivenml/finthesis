"""Where each kind of file is, using the historical downloader's own finding.

``data`` names one set of files: ``trades``, ``order-book``, ``bars-1m``,
``mark-1m``, ``index-1m``, ``funding``, ``open-interest``, ``quotes``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

from forge.historical.archives.config import AcquisitionInterval
from forge.historical.archives.models import DiscoveredArchive
from forge.historical.archives.sources.base import daily, overlaps
from forge.historical.archives.sources.exchanges import ExchangeSource
from forge.shared.errors import FinThesisError

from .targets import DataTarget


def _month(filename: str) -> tuple[datetime, datetime]:
    year, month = filename.removesuffix(".zip").split("-")[-2:]
    start = datetime(int(year), int(month), 1, tzinfo=UTC)
    return start, (start + timedelta(days=32)).replace(day=1)


def _day(filename: str) -> tuple[datetime, None]:
    return daily(filename), None


def _binance(
    source: ExchangeSource, target: DataTarget, data: str
) -> AsyncIterator[DiscoveredArchive]:
    family, _, step = data.partition("-")
    symbol = target.symbol
    root = {"spot": "data/spot/", "linear": "data/futures/um/", "inverse": "data/futures/cm/"}[
        target.category
    ]
    folder = {
        "bars": f"daily/klines/{symbol}/{step}/",
        "mark": f"daily/markPriceKlines/{symbol}/{step}/",
        # Index prices belong to the pair, not to one contract.
        "index": f"daily/indexPriceKlines/{symbol.split('_')[0]}/{step}/",
        "funding": f"monthly/fundingRate/{symbol}/",
        "open": f"daily/metrics/{symbol}/",
        "quotes": f"daily/bookTicker/{symbol}/",
    }[family]
    covers = _month if family == "funding" else _day
    # The request only says whose file it is; the folder says which kind.
    return source.bucket(target.request(), root + folder, covers)


async def find(
    source: ExchangeSource, target: DataTarget, data: str, interval: AcquisitionInterval
) -> AsyncIterator[DiscoveredArchive]:
    if data in ("trades", "option-trades"):
        found = source.discover(target.request(), interval)
    elif data == "order-book":
        found = source.discover(target.request("order_book_l2"), interval)
    elif target.source == "binance":
        found = _binance(source, target, data)
    elif target.source == "okx" and data in ("bars-1m", "funding"):
        funding = data == "funding"
        found = source.okx_history(
            target.request(),
            interval,
            module="3" if funding else "2",
            marker="fundingrates" if funding else "candlesticks",
            monthly=funding,
        )
    else:
        raise FinThesisError("That source has no files of this kind.")
    async for item in found:
        if overlaps(item, interval):
            yield item
