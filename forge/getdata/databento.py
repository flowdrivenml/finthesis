"""Databento, with the person's own key. The one source here that costs money.

The rule everything follows: nobody pays for something they did not see and
accept. Only ``Client.submit`` can cost money, only ``Orders.buy`` calls it,
once, and never a second time by itself. What is being ordered is on disk before
it is sent; an answer that is lost is looked for in Databento's own list of
orders. Everything else asked here is free: lists, names, prices, the state of
an order and the files of an order already paid for.

Historical data only, as batch downloads: paid once, downloaded again free for
30 days. https://databento.com/docs/api-reference-historical, read 29 December
2026.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import uuid
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import BaseModel, Field

from forge.datastore.store import Store
from forge.instruments.values import array, obj
from forge.shared.errors import FinThesisError
from forge.shared.http.configured import offline

from . import engine
from .targets import SourceTarget

API = "https://hist.databento.com/v0/"
TERMS = "Your agreement with Databento and the exchanges' own terms apply. Do not share this data."
# Their files stay this long after an order is finished.
KEPT_DAYS = 30
_TIMEOUT = httpx.Timeout(60.0, connect=20.0)
_SPARE = 1000**3
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")
_DAY_IN_NAME = re.compile(r"(?<!\d)(20\d{6})(?!\d)")

# What FinThesis calls a kind of data, and Databento's name for it.
SCHEMAS: dict[str, str] = {
    "bars-1d": "ohlcv-1d",
    "bars-1h": "ohlcv-1h",
    "bars-1m": "ohlcv-1m",
    "bars-1s": "ohlcv-1s",
    "trades": "trades",
    "quotes": "mbp-1",
    "levels": "mbp-10",
    "orders": "mbo",
    "option-trades": "trades",
}
# Plain names first. A market not named here is shown by its code.
MARKET_NAMES = {
    "GLBX.MDP3": "US futures (CME)",
    "IFEU.IMPACT": "European energy futures (ICE)",
    "IFUS.IMPACT": "US soft commodity futures (ICE)",
    "NDEX.IMPACT": "Natural gas and power futures (ICE)",
    "IFLL.IMPACT": "European interest rate futures (ICE)",
    "XEUR.EOBI": "European futures (Eurex)",
    "XCBF.PITCH": "Volatility futures (CFE)",
    "OPRA.PILLAR": "US stock options (all exchanges)",
    "EQUS.MINI": "US stocks (combined, smaller)",
    "EQUS.SUMMARY": "US stocks, daily summary",
    "XNAS.ITCH": "US stocks (Nasdaq)",
    "XNYS.PILLAR": "US stocks (NYSE)",
    "ARCX.PILLAR": "US stocks (NYSE Arca)",
    "DBEQ.BASIC": "US stocks (basic)",
    "IEXG.TOPS": "US stocks (IEX)",
}
Form = Literal["one", "front", "all"]
State = Literal["sending", "unclear", "ordered", "downloading", "done", "failed"]
_OPEN = ("sending", "unclear", "ordered", "downloading")


class Choice(BaseModel):
    """What the person chose. ``data`` is FinThesis's name for the kind."""

    dataset: str = Field(pattern=r"^[A-Z0-9]{2,12}\.[A-Z0-9]{2,16}$")
    data: str = Field(max_length=20)
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,30}$")
    form: Form = "one"
    first: date
    last: date

    def symbols(self) -> tuple[str, str]:
        """The symbol and how Databento is to read it."""
        name = self.name.strip().upper()
        if self.data == "option-trades":
            return f"{name.split('.')[0]}.OPT", "parent"
        if self.form == "front":
            return (name if "." in name else f"{name}.c.0"), "continuous"
        if self.form == "all":
            return f"{name.split('.')[0]}.FUT", "parent"
        return name, "raw_symbol"

    def target(self) -> SourceTarget:
        symbol, _ = self.symbols()
        kind = "option" if self.data == "option-trades" else "future"
        if self.dataset.startswith(("XNAS", "XNYS", "ARCX", "EQUS", "DBEQ", "IEXG")):
            kind = "option" if self.data == "option-trades" else "stock"
        return SourceTarget(
            source="databento",
            venue=self.dataset.lower().replace(".", "_"),
            type=kind,
            symbol=symbol.replace(" ", "_"),
            base=self.name.split(".")[0].upper().replace(" ", ""),
            quote="USD",
        )


class Order(BaseModel):
    id: str
    choice: Choice
    # The price that was on the button.
    price: float
    state: State = "sending"
    message: str = ""
    sent: str
    job: str = ""
    # Until when Databento keeps the files, when it has said.
    until: str = ""


# Databento


class Refused(FinThesisError):
    """Databento answered and did not accept."""


class Lost(FinThesisError):
    """Whether the request arrived is not known."""


class Client:
    def __init__(self, key: str, transport: httpx.BaseTransport | None = None) -> None:
        if offline():
            raise FinThesisError("Studio is offline. Unset FINTHESIS_OFFLINE=1 and retry.")
        self.key = key
        self.http = httpx.Client(
            transport=transport, timeout=_TIMEOUT, headers={"User-Agent": "FinThesis"}
        )

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *_: object) -> None:
        self.http.close()

    def _ask(
        self,
        method: str,
        path: str,
        params: Mapping[str, str] | None = None,
        form: Mapping[str, str] | None = None,
    ) -> Any:
        try:
            response = self.http.request(
                method,
                API + path,
                params=dict(params) if params else None,
                data=dict(form) if form else None,
                auth=(self.key, ""),
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise Refused("Databento could not be reached. Nothing was sent.") from None
        except httpx.HTTPError:
            raise Lost("The connection to Databento broke.") from None
        status = response.status_code
        if status in (401, 403):
            raise Refused("Databento did not accept the key, or your account may not see this.")
        if status == 402:
            raise Refused(
                "Databento says your account cannot pay for this. Check its billing page."
            )
        if status == 429:
            raise Refused("Databento says there were too many requests. Wait a minute.")
        if 400 <= status < 500:
            raise Refused(f"Databento did not accept this (HTTP {status}). Check the choice.")
        if status != 200:
            raise Lost(f"Databento answered HTTP {status}.")
        try:
            return response.json()
        except ValueError:
            raise Lost("Databento's answer could not be read.") from None

    # Free

    def datasets(self) -> list[str]:
        return [str(x) for x in self._ask("GET", "metadata.list_datasets")]

    def schemas(self, dataset: str) -> list[str]:
        return [str(x) for x in self._ask("GET", "metadata.list_schemas", {"dataset": dataset})]

    def span(self, dataset: str, schema: str = "") -> tuple[date, date]:
        """The first day, and the first day that is not there yet."""
        found = self._ask("GET", "metadata.get_dataset_range", {"dataset": dataset})
        try:
            per = obj(obj(obj(found).get("schema")).get(schema)) or obj(found)
            end = str(per["end"])
            # A day is there only when all of it is.
            return date.fromisoformat(str(per["start"])[:10]), date.fromisoformat(end[:10])
        except (KeyError, TypeError, ValueError, AttributeError):
            raise Refused("Databento's dates for this market could not be read.") from None

    def conditions(self, dataset: str, first: date, last: date) -> list[tuple[date, str]]:
        """The days with a known problem."""
        params = {"dataset": dataset, "start_date": str(first), "end_date": str(last)}
        found = self._ask("GET", "metadata.get_dataset_condition", params)
        try:
            return [
                (date.fromisoformat(str(item["date"])), str(item["condition"]))
                for item in found
                if item["condition"] != "available"
            ]
        except (KeyError, TypeError, ValueError):
            raise Refused("Databento's list of problem days could not be read.") from None

    def resolve(self, choice: Choice, first: date, end: date) -> bool:
        """Whether Databento knows the name on these days. True when only on some."""
        symbol, stype = choice.symbols()
        found = self._ask(
            "POST",
            "symbology.resolve",
            form={
                "dataset": choice.dataset,
                "symbols": symbol,
                "stype_in": stype,
                "stype_out": "instrument_id",
                "start_date": str(first),
                "end_date": str(end),
            },
        )
        answer = obj(found)
        if answer.get("not_found") or not answer.get("result"):
            raise Refused(f"Databento knows no “{symbol}” in this market on these days.")
        return bool(answer.get("partial"))

    def _asked(self, choice: Choice, first: date, last: date) -> dict[str, str]:
        symbol, stype = choice.symbols()
        return {
            "dataset": choice.dataset,
            "symbols": symbol,
            "schema": SCHEMAS[choice.data],
            "stype_in": stype,
            "start": str(first),
            "end": str(last + timedelta(days=1)),
        }

    def cost(self, choice: Choice, first: date, last: date) -> float:
        try:
            found = self._ask("POST", "metadata.get_cost", form=self._asked(choice, first, last))
        except Lost:
            raise Refused("The price could not be read, so nothing can be bought.") from None
        if isinstance(found, bool) or not isinstance(found, int | float):
            raise Refused("The price could not be read, so nothing can be bought.")
        if not math.isfinite(found) or found < 0:
            raise Refused("The price could not be read, so nothing can be bought.")
        return float(found)

    def size(self, choice: Choice, first: date, last: date) -> int:
        asked = self._asked(choice, first, last)
        found = self._ask("POST", "metadata.get_billable_size", form=asked)
        if isinstance(found, bool) or not isinstance(found, int) or found < 0:
            raise Refused("The size could not be read.")
        return found

    def job(self, job: str) -> dict[str, object]:
        found = self._ask("GET", "batch.get_job_details", {"job_id": job})
        if not isinstance(found, dict):
            raise Lost("Databento's answer could not be read.")
        return obj(cast("object", found))

    def jobs(self, since: str) -> list[dict[str, object]]:
        params = {"states": "queued,processing,done,expired", "since": since}
        found = self._ask("GET", "batch.list_jobs", params)
        return [obj(item) for item in array(found)]

    def files(self, job: str) -> list[dict[str, object]]:
        found = self._ask("GET", "batch.list_files", {"job_id": job})
        return [obj(item) for item in array(found)]

    def download(
        self, url: str, path: Path, size: int, digest: str, stopped: Callable[[], bool]
    ) -> None:
        """A file of an order already paid for. A broken one continues where it was."""
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or not (
            host == "databento.com" or host.endswith(".databento.com")
        ):
            raise FinThesisError("Databento named a file at an address Studio may not use.")
        part = path.with_name(path.name + ".part")
        have = part.stat().st_size if part.exists() else 0
        if have >= size:
            part.unlink(missing_ok=True)
            have = 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        auth: tuple[str, str] | None = (self.key, "")
        for _ in range(3):
            try:
                with self.http.stream("GET", url, headers=headers, auth=auth) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        url = urljoin(url, response.headers.get("location", ""))
                        if urlsplit(url).scheme != "https":
                            raise FinThesisError("Databento sent the file somewhere unsafe.")
                        # The key stays with Databento.
                        auth = None
                        continue
                    if response.status_code not in (200, 206):
                        raise FinThesisError(
                            f"A file was not sent (HTTP {response.status_code}). Press Continue."
                        )
                    with part.open("ab" if response.status_code == 206 else "wb") as out:
                        for chunk in response.iter_bytes(1024 * 1024):
                            if stopped():
                                raise engine.Stopped
                            out.write(chunk)
                break
            except httpx.HTTPError:
                raise FinThesisError("The download broke off. Press Continue.") from None
            except OSError:
                raise FinThesisError(
                    "The file could not be written. Check the free disk space, then Continue."
                ) from None
        if part.stat().st_size < size:
            raise FinThesisError("The download broke off. Press Continue.")
        if part.stat().st_size != size or _digest(part) != digest:
            part.unlink(missing_ok=True)
            raise FinThesisError(
                "A file did not match Databento's fingerprint and was thrown away. Press Continue."
            )
        os.replace(part, path)

    # The one request that costs money

    def submit(self, choice: Choice, first: date, last: date) -> str:
        """Sent once. Whoever calls this decides nothing about trying again."""
        form = self._asked(choice, first, last) | {
            "stype_out": "instrument_id",
            "encoding": "dbn",
            "compression": "zstd",
            "split_duration": "day",
            "delivery": "download",
        }
        found = self._ask("POST", "batch.submit_job", form=form)
        job = obj(found).get("id")
        if not isinstance(job, str) or not _NAME.fullmatch(job):
            raise Lost("Databento did not say the order's number.")
        return job


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return "sha256:" + hashlib.file_digest(file, "sha256").hexdigest()


# Orders on this computer


class Orders:
    def __init__(self, data_root: Path, folder: str, store: Callable[[], Store]) -> None:
        self.data_root = data_root
        self.downloads = data_root / folder
        self.folder = self.downloads / "databento"
        self.store = store

    @contextmanager
    def _held(self, name: str = "orders") -> Generator[None]:
        """One at a time, also between two Studios on the same folder."""
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / ".gitignore").write_text("*\n")
        with (self.folder / f"{name}.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def all(self) -> list[Order]:
        try:
            text = (self.folder / "orders.json").read_text()
        except FileNotFoundError:
            return []
        try:
            return [Order.model_validate(item) for item in json.loads(text)]
        except (ValueError, TypeError):
            # Without this list a second payment could not be ruled out.
            raise FinThesisError(
                f"The list of orders cannot be read: {self.folder / 'orders.json'}. "
                "Nothing can be bought until it is repaired."
            ) from None

    def _write(self, orders: list[Order]) -> None:
        temporary = self.folder / f".{uuid.uuid4().hex}.tmp"
        with temporary.open("w") as file:
            json.dump([o.model_dump(mode="json") for o in orders], file, indent=1)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, self.folder / "orders.json")
        directory = os.open(self.folder, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def find(self, identity: str) -> Order:
        for order in self.all():
            if order.id == identity:
                return order
        raise FinThesisError("There is no such order.")

    def change(self, identity: str, **values: object) -> Order:
        with self._held():
            orders = self.all()
            for at, order in enumerate(orders):
                if order.id == identity:
                    orders[at] = order.model_copy(update=values)
                    self._write(orders)
                    return orders[at]
        raise FinThesisError("There is no such order.")

    def dismiss(self, identity: str) -> None:
        """Only after the person has looked at Databento and found no order."""
        if self.find(identity).state != "unclear":
            raise FinThesisError("Only an order that is unclear can be set aside.")
        self.change(identity, state="failed", message="You checked: Databento has no such order.")

    def limit(self) -> float | None:
        try:
            return float((self.folder / "limit").read_text())
        except (OSError, ValueError):
            return None

    def set_limit(self, value: float | None) -> None:
        with self._held():
            if value is None:
                (self.folder / "limit").unlink(missing_ok=True)
            elif not math.isfinite(value) or value < 0:
                raise FinThesisError("Write an amount in dollars.")
            else:
                (self.folder / "limit").write_text(str(value))

    def name_of(self, choice: Choice) -> str:
        return choice.target().dataset(choice.data)

    def here(self, name: str) -> set[date]:
        """The days bought before whose files are still on this computer."""
        files = engine.held_files(self.store(), name)
        jobs = {str(f.get("url") or "").split("job=")[-1] for f in files}
        found: set[date] = set()
        for order in self.all():
            if order.state == "done" and order.job in jobs and self.name_of(order.choice) == name:
                first, last = order.choice.first, order.choice.last
                found.update(first + timedelta(days=n) for n in range((last - first).days + 1))
        return found

    def missing(self, choice: Choice) -> list[tuple[date, date]]:
        """The runs of chosen days that are not here yet."""
        have = self.here(self.name_of(choice))
        runs: list[tuple[date, date]] = []
        day = choice.first
        while day <= choice.last:
            if day not in have:
                if runs and runs[-1][1] == day - timedelta(days=1):
                    runs[-1] = (runs[-1][0], day)
                else:
                    runs.append((day, day))
            day += timedelta(days=1)
        return runs

    def buy(self, client: Client, choice: Choice, shown: float) -> Order:
        """Pays for ``choice`` once. ``shown`` is the price on the button."""
        with self._held("buy"):
            for order in self.all():
                if order.state in _OPEN and order.choice == choice:
                    return order
            name = self.name_of(choice)
            for order in self.all():
                if (
                    order.state in _OPEN
                    and self.name_of(order.choice) == name
                    and order.choice.first <= choice.last
                    and choice.first <= order.choice.last
                ):
                    raise FinThesisError(
                        "Some of these days are already on order. Nothing was bought."
                    )
            if self.missing(choice) != [(choice.first, choice.last)]:
                raise FinThesisError("You already have some of these days. See the price again.")
            price = client.cost(choice, choice.first, choice.last)
            if round(price * 100) > round(shown * 100):
                raise FinThesisError(
                    f"The price is now about ${price:,.2f}, more than you saw. "
                    "Nothing was bought. See the price again."
                )
            limit = self.limit()
            if limit is not None and price > limit:
                raise FinThesisError(
                    f"This is above your limit of ${limit:,.2f} for one purchase. Nothing was sent."
                )
            if (
                shutil.disk_usage(self.folder).free
                < client.size(choice, choice.first, choice.last) + _SPARE
            ):
                raise FinThesisError("There is not enough free disk space. Nothing was bought.")
            order = Order(
                id=uuid.uuid4().hex,
                choice=choice,
                price=round(price, 2),
                sent=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            with self._held():
                self._write([*self.all(), order])
            try:
                job = client.submit(choice, choice.first, choice.last)
            except Refused as error:
                return self.change(order.id, state="failed", message=f"{error} Nothing was bought.")
            except Lost:
                return self.look_for(client, self.change(order.id, state="unclear"))
            return self.change(order.id, state="ordered", job=job, message="Ordered.")

    def look_for(self, client: Client, order: Order) -> Order:
        """An answer was lost. Look in Databento's list; never send again."""
        unclear = (
            "Whether Databento received this order is not known. Look at your downloads page "
            "at Databento before buying it again."
        )
        symbol, _ = order.choice.symbols()
        schema = SCHEMAS[order.choice.data]
        since = datetime.fromisoformat(order.sent) - timedelta(minutes=10)
        claimed = {o.job for o in self.all()}
        matching: list[str] = []
        try:
            for found in client.jobs(since.isoformat()):
                job = str(found.get("id") or "")
                if not _NAME.fullmatch(job) or job in claimed:
                    continue
                said = client.job(job)
                symbols = said.get("symbols")
                if (
                    said.get("dataset") == order.choice.dataset
                    and said.get("schema") == schema
                    and (symbols if isinstance(symbols, list) else str(symbols).split(","))
                    == [symbol]
                    and str(said.get("start"))[:10] == str(order.choice.first)
                    and str(said.get("end"))[:10] == str(order.choice.last + timedelta(days=1))
                ):
                    matching.append(job)
        except FinThesisError:
            return self.change(order.id, state="unclear", message=unclear)
        if len(matching) == 1:
            return self.change(
                order.id, state="ordered", job=matching[0], message="Found at Databento."
            )
        return self.change(order.id, state="unclear", message=unclear)

    def advance(self, client: Client, identity: str, stopped: Callable[[], bool]) -> Order:
        """One free step for an order already made. It never pays."""
        order = self.find(identity)
        if order.state in ("sending", "unclear"):
            return self.look_for(client, order)
        if not order.job or order.state not in ("ordered", "downloading", "done"):
            return order
        said = client.job(order.job)
        state = str(said.get("state") or "")
        until = str(said.get("ts_expiration") or "")[:10]
        if state == "expired":
            return self.change(
                identity,
                state="failed",
                message="Databento no longer keeps these files. Buying again would cost again.",
            )
        if state != "done":
            return self.change(
                identity, state="ordered", message="Databento is preparing your files."
            )
        self.change(identity, state="downloading", until=until, message="Downloading.")
        self._fetch(client, self.find(identity), stopped)
        return self.change(identity, state="done", message="Done.")

    def _fetch(self, client: Client, order: Order, stopped: Callable[[], bool]) -> None:
        into = self.folder / "jobs" / order.job
        into.mkdir(parents=True, exist_ok=True)
        target = order.choice.target()
        name = self.name_of(order.choice)
        kept: list[dict[str, object]] = []
        for item in client.files(order.job):
            filename = str(item.get("filename") or "")
            url = str(obj(item.get("urls")).get("https") or "")
            size, digest = item.get("size"), str(item.get("hash") or "")
            if not _NAME.fullmatch(filename) or not isinstance(size, int) or not url:
                raise FinThesisError("Databento's list of files could not be read.")
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise FinThesisError("Databento gave no fingerprint for a file.")
            path = into / filename
            if not (path.is_file() and path.stat().st_size == size and _digest(path) == digest):
                if shutil.disk_usage(into).free < size + _SPARE:
                    raise FinThesisError("There is not enough free disk space. Then Continue.")
                client.download(url, path, size, digest, stopped)
            found = _DAY_IN_NAME.search(filename)
            if not filename.endswith(".dbn.zst") or not found:
                continue
            day = datetime.strptime(found[1], "%Y%m%d").date()
            start = int(datetime.combine(day, datetime.min.time(), UTC).timestamp()) * 10**9
            kept.append(
                {
                    "path": str(path),
                    "fingerprint": digest,
                    "bytes": size,
                    "start_time": start,
                    "end_time": start + 86_400 * 10**9 - 1,
                    "url": f"{API}batch.list_files?job={order.job}",
                    "key": f"{day}_{day}_1",
                }
            )
        if kept:
            engine.add_raw(
                self.store(),
                self.downloads,
                target,
                order.choice.data,
                name,
                kept,
                False,
                format="dbn.zst",
                terms=TERMS,
                schema=SCHEMAS[order.choice.data],
            )

    def said_on_delete(self, name: str, today: date) -> str:
        """What deleting bought data would mean."""
        bought = [o for o in self.all() if o.state == "done" and self.name_of(o.choice) == name]
        if not bought:
            return ""
        ends = [date.fromisoformat(o.until) for o in bought if o.until]
        if ends and min(ends) >= today:
            return (
                f"You paid for this. Until {min(ends):%-d %B} you can download it again free. "
                "After that, you would pay again."
            )
        return "You paid for this. Getting it again would cost again."
