"""The lists of stocks, ETFs, indices and currencies from FinanceDatabase.

github.com/JerBouma/FinanceDatabase, MIT licence, Copyright (c) 2023 Jeroen
Bouma. Downloaded only when the user asks; nothing of it is in this repository.
The long ``summary`` texts are left out: where they come from is not clear.
"""

import io
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
import polars as pl

from forge.instruments import places, store
from forge.instruments.model import HISTORY, LIST_TYPES, SCHEMA
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.configured import open_configured_http_client
from forge.shared.ownership import OwnershipConflictError, acquire_file_lock

NAME = "financedatabase"
URL = "https://raw.githubusercontent.com/JerBouma/FinanceDatabase/main/compression/{}.parquet"
# Market to the project's file.
FILES = {"stocks": "equities", "etfs": "etfs", "indices": "indices", "forex": "currencies"}
_NEEDED = {
    "stocks": ("symbol", "name", "currency", "mic", "country", "delisted", "isin"),
    "etfs": ("symbol", "name", "currency", "mic", "category_group"),
    "indices": ("symbol", "name", "currency", "mic", "category_group"),
    "forex": ("symbol", "name", "base_currency", "quote_currency"),
}
_LIMIT = 100 * 1024 * 1024
# A list that loses more than this many, and more than this share, keeps its old version.
_DROP, _SHARE = 20, 0.2
_NOT_LISTED = "removed"


@dataclass
class ListResult:
    market: str
    ok: bool = False
    count: int = 0
    added: int = 0
    changed: int = 0
    gone: int = 0
    size: int = 0
    seconds: float = 0.0
    message: str = ""


def path_of(data_root: Path, market: str) -> Path:
    return store.folder(data_root) / "lists" / f"{NAME}-{FILES[market]}.parquet"


def _text(source: pl.DataFrame, name: str) -> pl.Expr:
    """A column of the file as text, empty where the file has none."""
    if name not in source.columns:
        return pl.lit(None, pl.String)
    value = pl.col(name).cast(pl.String).str.strip_chars()
    return pl.when(value == "").then(None).otherwise(value)


def convert(market: str, content: bytes) -> pl.DataFrame:
    """The downloaded file in our columns, without history."""
    try:
        source = pl.read_parquet(io.BytesIO(content))
    except (pl.exceptions.PolarsError, OSError) as error:
        raise FinThesisError("The downloaded file could not be read.") from error
    missing = [name for name in _NEEDED[market] if name not in source.columns]
    if missing:
        raise FinThesisError(f"The file no longer has {', '.join(missing)}.")
    if "summary" in source.columns:
        source = source.drop("summary")
    source = source.filter(pl.col("symbol").is_not_null()).unique(
        "symbol", keep="first", maintain_order=True
    )

    def text(name: str) -> pl.Expr:
        return _text(source, name)

    delisted = (
        pl.col("delisted").cast(pl.String).str.to_lowercase() == "true"
        if "delisted" in source.columns
        else pl.lit(False)
    )
    mic = text("mic")
    company = (
        pl.coalesce(text("shareclass_figi"), text("isin"))
        if market == "stocks"
        else pl.lit(None, pl.String)
    )
    values: dict[str, pl.Expr] = {
        "exchange": pl.lit(NAME),
        "section": pl.lit(FILES[market]),
        "symbol": pl.col("symbol"),
        "type": pl.lit(LIST_TYPES[market]),
        "market": pl.lit(market),
        "status": pl.when(delisted.fill_null(False))
        .then(pl.lit("delisted"))
        .otherwise(pl.lit("trading")),
        "name": pl.coalesce(text("name"), pl.col("symbol")),
        "country": text("country"),
        "listed_in_country": mic.replace_strict(
            places.COUNTRY, default=None, return_dtype=pl.String
        ),
        "mic": mic,
        "exchange_name": pl.coalesce(
            mic.replace_strict(places.NAMES, default=None, return_dtype=pl.String), mic
        ),
        "currency": text("currency"),
        "sector": text("sector"),
        "industry": text("industry"),
        "category": text("category_group"),
        "isin": text("isin"),
        "figi": text("figi"),
        "company_key": company,
        "base": text("base_currency"),
        "quote": text("quote_currency"),
        "source": pl.lit(NAME),
        "everything": pl.struct(source.columns).struct.json_encode(),
    }
    return source.select(
        (values[name] if name in values else pl.lit(None)).cast(dtype).alias(name)
        for name, dtype in SCHEMA.items()
    )


def merge(old: pl.DataFrame, new: pl.DataFrame, now: int) -> tuple[pl.DataFrame, ListResult]:
    """The same history as every other list: a changed row is closed and a new one
    opened. A symbol that disappears is "removed" from the list, not delisted."""
    at = pl.lit(now).cast(SCHEMA["valid_from"])
    market = str(new["market"][0])
    result = ListResult(market, count=new.height)
    open_ = old.filter(pl.col("valid_to").is_null())
    closed = old.filter(pl.col("valid_to").is_not_null())
    listed = open_.filter(pl.col("status") != _NOT_LISTED)
    missing = listed.join(new.select("symbol"), on="symbol", how="anti")
    if missing.height > _DROP and missing.height > _SHARE * listed.height:
        raise FinThesisError(
            f"{missing.height} of {listed.height} instruments are suddenly missing."
        )
    compared = [name for name in SCHEMA if name not in (*HISTORY, "source", "symbol")]
    previous = open_.select(
        "symbol", "first_seen", "valid_from", *(pl.col(n).alias(f"old {n}") for n in compared)
    )
    joined = new.drop(HISTORY).join(previous, on="symbol", how="left")
    known = pl.col("old type").is_not_null()
    same = known & pl.all_horizontal(pl.col(n).eq_missing(pl.col(f"old {n}")) for n in compared)
    joined = joined.with_columns(same=same, known=known)
    columns = list(SCHEMA)
    kept = joined.filter("same").with_columns(
        valid_to=pl.lit(None, SCHEMA["valid_to"]), last_seen=at
    )
    fresh = joined.filter(~pl.col("same")).with_columns(
        valid_from=at,
        valid_to=pl.lit(None, SCHEMA["valid_to"]),
        first_seen=pl.coalesce("first_seen", at),
        last_seen=at,
    )
    replaced = open_.join(
        joined.filter(pl.col("known") & ~pl.col("same")).select("symbol"), on="symbol", how="semi"
    ).with_columns(valid_to=at)
    gone = missing.with_columns(valid_to=at)
    removed = missing.with_columns(
        status=pl.lit(_NOT_LISTED), valid_from=at, valid_to=pl.lit(None, SCHEMA["valid_to"])
    )
    # Already removed and still absent: as it was.
    away = open_.filter(pl.col("status") == _NOT_LISTED).join(
        new.select("symbol"), on="symbol", how="anti"
    )
    result.added = joined.filter(~pl.col("known")).height
    result.changed = replaced.height
    result.gone = missing.height
    result.ok = True
    parts = (closed, replaced, gone, away, removed, kept, fresh)
    return pl.concat([part.select(columns) for part in parts]), result


async def fetch(
    data_root: Path,
    markets: Sequence[str],
    *,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], int] = time.time_ns,
    done: Callable[[ListResult], None] | None = None,
) -> list[ListResult]:
    """Download the named lists, one after another. A list that fails stays as it was."""
    unknown = sorted(set(markets) - set(FILES))
    if unknown:
        raise FinThesisError(f"There is no list for {', '.join(unknown)}.")
    results: list[ListResult] = []
    async with open_configured_http_client(settings or HttpSettings(), transport=transport) as http:
        for market in markets:
            started = time.monotonic()
            result = ListResult(market)
            path = path_of(data_root, market)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                lock = acquire_file_lock(path.with_name(f".{market}.lock"))
            except OwnershipConflictError:
                result.message = "This list is already being downloaded."
            else:
                try:
                    response = await http.get(URL.format(FILES[market]), max_response_bytes=_LIMIT)
                    new = convert(market, response.content)
                    if not new.height:
                        raise FinThesisError("The list was empty.")
                    old = store.load(path) if path.exists() else pl.DataFrame(schema=SCHEMA)
                    now = clock()
                    table, result = merge(old, new, now)
                    result.size = len(response.content)
                    store.write_table(path, table, {"updated": store.stamp(now)})
                except httpx.HTTPStatusError as error:
                    result.message = (
                        f"The download answered with HTTP {error.response.status_code}."
                    )
                except httpx.HTTPError:
                    result.message = "The download did not finish. Try again."
                except FinThesisError as error:
                    result.message = str(error)
                except (OSError, pl.exceptions.PolarsError) as error:
                    result.message = f"The list could not be saved or read: {error}"
                finally:
                    lock.close()
            result.seconds = time.monotonic() - started
            results.append(result)
            if done:
                done(result)
    return results
