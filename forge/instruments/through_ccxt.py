"""More exchanges through CCXT, which stays optional and outside FinThesis.

CCXT runs in a separate process in the user's own environment, one process per
exchange. Only what it answers is read here, so nothing of CCXT is imported.
"""

import ast
import asyncio
import os
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from forge.instruments.model import EXCHANGES, Row
from forge.instruments.values import (
    array,
    coin,
    decimal,
    dump,
    exact,
    milliseconds,
    obj,
    parse,
    positive,
    step,
    text,
)
from forge.lab.environments import selection
from forge.lab.environments.management import all_managed
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

WORKER = Path(__file__).with_name("ccxt_worker.py")
TIMEOUT = 180.0
# Exchanges asked at the same time.
AT_ONCE = 3
_ANSWER_LIMIT = 256 * 1024**2

POPULAR = {
    "kraken": "Kraken",
    "krakenfutures": "Kraken Futures",
    "coinbase": "Coinbase",
    "kucoin": "KuCoin",
    "mexc": "MEXC",
    "htx": "HTX",
    "bingx": "BingX",
    "cryptocom": "Crypto.com",
    "bitfinex": "Bitfinex",
    "lighter": "Lighter",
    "dydx": "dYdX",
    "aster": "Aster",
}
# Our own exchanges and every other version of them that CCXT has.
_OURS = (*EXCHANGES, "gate", "myokx")
# Common details that an exchange works out from the current price. They are kept
# as the newest value and make no history, or each refresh would be a change.
LIVE = {"bingx": frozenset(("smallest_order",))}
_LEFT_OUT = frozenset(("kucoinfutures", "kalshi", "polymarket", "interactivebrokers"))

_TYPES = {"spot": "spot", "swap": "perpetual", "future": "future", "option": "option"}


class CcxtError(FinThesisError):
    """CCXT could not give a list. The message says why in plain words."""


@dataclass(frozen=True)
class Installation:
    """One environment that has CCXT."""

    environment: str
    name: str
    version: str


def offered(name: str) -> bool:
    return (
        name.isascii() and name.isalnum() and name not in _LEFT_OUT and not name.startswith(_OURS)
    )


def _site(paths: ProjectPaths, environment: str) -> Path | None:
    """The folder of installed packages, read without starting that Python."""
    try:
        env = selection.load(paths, environment)
        folder = selection.directory(paths, env)
    except (FinThesisError, OSError):
        return None
    return next(iter(folder.glob("lib/python*/site-packages")), None)


def installations(paths: ProjectPaths) -> list[Installation]:
    """Every environment of the user's own that has CCXT."""
    found: list[Installation] = []
    try:
        managed = all_managed(paths)
    except (FinThesisError, OSError):
        return []
    for env in managed:
        site = _site(paths, env.id)
        if site is None or not (site / "ccxt" / "__init__.py").is_file():
            continue
        versions = [p.name[5:-10] for p in site.glob("ccxt-*.dist-info")]
        if versions:
            found.append(Installation(env.id, env.name, versions[0]))
    return sorted(found, key=lambda item: (item.name.casefold(), item.environment))


def installation(paths: ProjectPaths, chosen: str | None = None) -> Installation | None:
    """The chosen environment if it has CCXT, otherwise the first that does."""
    found = installations(paths)
    return next((item for item in found if item.environment == chosen), None) or next(
        iter(found), None
    )


def listing(paths: ProjectPaths, environment: str) -> list[str]:
    """The exchanges of that CCXT that can be added, popular ones first."""
    site = _site(paths, environment)
    if site is None:
        return []
    names: list[str] = []
    try:
        tree = ast.parse((site / "ccxt" / "__init__.py").read_bytes())
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "exchanges" for target in node.targets
            ):
                names = [str(item) for item in array(ast.literal_eval(node.value))]
    except (OSError, SyntaxError, ValueError):
        return []
    found = [name for name in names if offered(name)]
    order = {name: index for index, name in enumerate(POPULAR)}
    return sorted(found, key=lambda name: (order.get(name, len(order)), name))


def _environment() -> dict[str, str]:
    """What the worker may see: enough to reach the network, and nothing secret."""
    keep = ("PATH", "HOME", "LANG", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE")
    proxies = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY")
    keep = (*keep, *proxies, *(name.lower() for name in proxies))
    return {name: os.environ[name] for name in keep if name in os.environ}


async def run(
    python: Path,
    lease: int | None,
    exchange: str,
    *,
    limit: float = TIMEOUT,
    worker: Path = WORKER,
) -> dict[str, object]:
    """What the worker answered. It is killed when it takes too long or is stopped."""
    with TemporaryDirectory(prefix="finthesis-ccxt-") as folder:
        answer = Path(folder) / "answer.json"
        process = await asyncio.create_subprocess_exec(
            str(python),
            "-I",
            str(worker),
            exchange,
            str(answer),
            str(int(limit) + 30),
            cwd=folder,
            env=_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=() if lease is None else (lease,),
            start_new_session=True,
        )
        try:
            await asyncio.wait_for(process.wait(), limit)
        except TimeoutError:
            raise CcxtError(f"No answer within {limit:.0f} seconds, so it was stopped.") from None
        finally:
            if process.returncode is None:
                os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
        if not answer.is_file() or process.returncode:
            raise CcxtError(f"CCXT stopped unexpectedly (code {process.returncode}).")
        if answer.stat().st_size > _ANSWER_LIMIT:
            raise CcxtError("The answer was larger than the size limit.")
        try:
            result = obj(parse(answer.read_bytes()))
        except ValueError as error:
            raise CcxtError("CCXT's answer could not be read.") from error
    if "error" in result:
        raise CcxtError(reason(str(result["error"]), str(result.get("message", ""))))
    return result


def reason(error: str, message: str) -> str:
    """CCXT's error in plain words."""
    low = message.lower()
    if any(
        mark in low for mark in (" 403", " 451", "restricted location", "not available in your")
    ):
        return "The exchange refused this computer or country."
    if error in ("AuthenticationError", "ArgumentsRequired", "AccountSuspended") or (
        "apikey" in low or "api key" in low
    ):
        return "This exchange needs a login, which FinThesis never asks for."
    if error == "PermissionDenied":
        return "The exchange refused this computer, or wants a login."
    if error == "RequestTimeout":
        return "The exchange did not answer in time."
    if error in ("RateLimitExceeded", "DDoSProtection"):
        return "The exchange asked to slow down. Try again later."
    if error in ("NetworkError", "ExchangeNotAvailable", "OnMaintenance"):
        return "The exchange could not be reached. It may be blocked here."
    return f"CCXT could not read this exchange ({error})."


def _fee(value: object, info: dict[str, object], side: str) -> object:
    """CCXT's fee, only if the exchange's own record states it.

    CCXT fills some fees with standard values of its own. A record states a fee
    as a fraction, a percentage or in hundredths of a percent.
    """
    number = exact(value)
    if number is None:
        return None
    for key, raw in info.items():
        name = key.lower()
        if side not in name or not ("fee" in name or "commission" in name):
            continue
        if any(word in name for word in ("coefficient", "multiplier", "discount", "rebate")):
            continue
        # A schedule by volume lists [volume, fee]; the first is the standard one.
        first = array(raw)[:1]
        if first:
            raw = (array(first[0]) or [None])[-1]
        stated = decimal(raw)
        if stated is not None and number in (stated, stated / 100, stated / 10000):
            return number
    return None


def _leverage(value: object, info: dict[str, object]) -> object:
    """CCXT's maximum leverage, only if the record states it. CCXT fills in 1 elsewhere."""
    number = positive(value)
    stated = (
        decimal(entry)
        for key, raw in info.items()
        if "leverage" in key.lower()
        for entry in (array(raw) or [raw])
    )
    return number if number is not None and number in stated else None


def _step(value: object, precision: str) -> object:
    if precision == "tick":
        return positive(value)
    if precision == "places":
        return step(value)
    return None  # A number of significant digits is not a step.


def _section(market: dict[str, object], kind: str) -> str:
    """CCXT's type, plus linear or inverse."""
    if market.get("inverse") is True:
        return f"{kind}-inverse"
    return f"{kind}-linear" if market.get("linear") is True else kind


def _row(
    exchange: str, market: dict[str, object], precision: str, version: str, now: int
) -> tuple[str, Row]:
    """One market as CCXT gives it, as our section and row."""
    symbol = text(market.get("id"))
    kind = text(market.get("type"))
    if symbol is None or kind is None:
        raise ValueError("A required text is missing.")
    section = _section(market, kind)
    side = section.partition("-")[2]
    base, quote = text(market.get("base")), text(market.get("quote"))
    name, multiplier = coin(base) if base else (None, None)
    expires = milliseconds(market.get("expiry"))
    active = market.get("active")
    if expires is not None and expires <= now:
        status = "expired"
    else:
        status = "trading" if active is True else "paused" if active is False else None
    info = market.get("info")
    record = obj(cast("object", info)) if isinstance(info, dict) else {"info": info} if info else {}
    contract = market.get("contract") is True
    size = positive(market.get("contractSize")) if contract else None
    option = text(market.get("optionType"))
    smallest = positive(market.get("smallest_amount"))
    # HTX counts orders in contracts, but CCXT reports the contract size as the smallest one.
    if exchange == "htx" and contract:
        smallest = None
    return section, {
        "section": section,
        "symbol": symbol,
        "type": _TYPES.get(kind, "other"),
        "base": base,
        "quote": quote,
        "settle": text(market.get("settle")),
        "coin": name,
        "coin_multiplier": multiplier,
        "status": status,
        "listed": milliseconds(market.get("created")),
        "expires": expires,
        "delisted": None,
        "strike": positive(market.get("strike")),
        "option": option.lower() if option else None,
        "price_step": _step(market.get("price_precision"), precision),
        "size_step": _step(market.get("amount_precision"), precision),
        "smallest_order": smallest,
        "smallest_order_value": positive(market.get("smallest_cost")),
        "contract_size": size,
        # CCXT counts a linear contract in the base coin and an inverse one in the quote.
        "contract_size_unit": (base if side == "linear" else quote if side else None)
        if size
        else None,
        "max_leverage": _leverage(market.get("max_leverage"), record),
        "funding_hours": None,
        "maker_fee": _fee(market.get("maker"), record, "maker"),
        "taker_fee": _fee(market.get("taker"), record, "taker"),
        "everything": dump(record),
        "source": f"ccxt {version}",
    }


@dataclass
class Answer:
    label: str
    version: str
    # The readable markets of each section, and what could not be read.
    rows: dict[str, list[Row]]
    unreadable: dict[str, set[str]]
    unnamed: int


def read(exchange: str, result: dict[str, object], now: int) -> Answer:
    """The worker's answer as rows of our columns."""
    version = text(result.get("version"))
    markets = result.get("markets")
    if version is None or not isinstance(markets, list):
        raise CcxtError("CCXT's answer has no list of instruments.")
    precision = str(result.get("precision"))
    answer = Answer(text(result.get("name")) or exchange, version, {}, {}, 0)
    seen: set[tuple[str, str]] = set()
    for market in map(obj, array(result["markets"])):
        try:
            section, row = _row(exchange, market, precision, version, now)
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
            symbol = text(market.get("id"))
            if symbol and (kind := text(market.get("type"))):
                answer.unreadable.setdefault(_section(market, kind), set()).add(symbol)
            else:
                answer.unnamed += 1
            continue
        if (section, str(row["symbol"])) in seen:
            answer.unreadable.setdefault(section, set()).add(str(row["symbol"]))
            continue
        seen.add((section, str(row["symbol"])))
        answer.rows.setdefault(section, []).append(row | {"exchange": exchange})
    return answer
