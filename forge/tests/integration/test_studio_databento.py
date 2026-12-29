"""Databento against a pretend server, with an invented key. Every paid request
is counted: more than one for one purchase is a failure."""

import hashlib
import json
import shutil
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi import FastAPI

from forge.getdata import databento, engine, notebook
from forge.getdata.more.keys import Keys
from forge.shared.errors import FinThesisError
from forge.startup.context import build_context
from forge.studio import databento as page
from forge.tests.unit.getdata.more_sources import context, queue

KEY = "db-" + "invented" * 3 + "bento"
FIRST, LAST = date(2026, 3, 2), date(2026, 3, 3)


class Usage(NamedTuple):
    total: int
    used: int
    free: int


def full(path: object) -> Usage:
    return Usage(1, 1, 10)


class Vault:
    def __init__(self) -> None:
        self.value: str | None = KEY

    def load(self) -> str | None:
        return self.value

    def save(self, value: str) -> None:
        self.value = value

    def delete(self) -> None:
        self.value = None


class Pretend:
    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []
        self.paid: list[dict[str, str]] = []
        self.price: object = 2.59
        self.size = 1000
        self.state = "done"
        # What happens to a submit: "ok", "lost" after it arrived, "nothing" arrived,
        # "refused" or "busy".
        self.submit = "ok"
        self.broken = self.wrong = self.unknown = False

    def content(self, day: date) -> bytes:
        return f"invented dbn for {day}".encode() * 20

    def days(self, job: int) -> list[date]:
        asked = self.paid[job]
        first, end = date.fromisoformat(asked["start"]), date.fromisoformat(asked["end"])
        return [first + timedelta(days=n) for n in range((end - first).days)]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        assert request.url.host in ("hist.databento.com", "api.databento.com")
        name = request.url.path.removeprefix("/v0/")
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        params = dict(request.url.params)
        if name == "metadata.list_datasets":
            return httpx.Response(200, json=["XNAS.ITCH", "GLBX.MDP3"])
        if name == "metadata.list_schemas":
            return httpx.Response(200, json=["trades", "ohlcv-1d"])
        if name == "metadata.get_dataset_range":
            return httpx.Response(
                200, json={"start": "2018-05-01T00:00:00Z", "end": "2026-12-29T00:00:00Z"}
            )
        if name == "metadata.get_dataset_condition":
            return httpx.Response(
                200,
                json=[
                    {"date": str(FIRST), "condition": "degraded"},
                    {"date": str(LAST), "condition": "available"},
                ],
            )
        if name == "symbology.resolve":
            found = {} if self.unknown else {form["symbols"]: [{"s": "1"}]}
            return httpx.Response(200, json={"result": found, "not_found": [], "partial": []})
        if name == "metadata.get_cost":
            return httpx.Response(200, json=self.price)
        if name == "metadata.get_billable_size":
            return httpx.Response(200, json=self.size)
        if name == "batch.submit_job":
            assert request.method == "POST"
            if self.submit == "refused":
                return httpx.Response(422, json={"detail": f"no, {KEY}"})
            if self.submit == "busy":
                return httpx.Response(429)
            if self.submit == "nothing":
                raise httpx.ReadTimeout("lost", request=request)
            self.paid.append(form)
            if self.submit == "lost":
                raise httpx.ReadTimeout("lost", request=request)
            return httpx.Response(200, json={"id": f"JOB-{len(self.paid) - 1}"})
        if name == "batch.list_jobs":
            return httpx.Response(200, json=[{"id": f"JOB-{n}"} for n in range(len(self.paid))])
        if name == "batch.get_job_details":
            asked = self.paid[int(params["job_id"].split("-")[1])]
            return httpx.Response(
                200,
                json=asked | {"state": self.state, "ts_expiration": "2027-01-27T10:00:00Z"},
            )
        if name == "batch.list_files":
            job = int(params["job_id"].split("-")[1])
            files = [
                (f"glbx-mdp3-{day:%Y%m%d}.trades.dbn.zst", self.content(day))
                for day in self.days(job)
            ]
            files.append(("metadata.json", b"{}"))
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": name,
                        "size": len(content),
                        "hash": "sha256:" + hashlib.sha256(content).hexdigest(),
                        "urls": {
                            "https": f"https://api.databento.com/v0/batch/download/{job}/{name}"
                        },
                    }
                    for name, content in files
                ],
            )
        assert name.startswith("batch/download/")
        _, _, job, filename = name.split("/")
        if filename == "metadata.json":
            content = b"{}"
        else:
            stamp = filename.split("-")[2].split(".")[0]
            content = self.content(datetime.strptime(stamp, "%Y%m%d").date())
        if self.wrong:
            content = bytes(len(content))
        have = int(request.headers.get("range", "bytes=0-")[6:-1])
        if self.broken:
            self.broken = False
            return httpx.Response(200, content=content[: len(content) // 2])
        return httpx.Response(206 if have else 200, content=content[have:])


class Here:
    def __init__(self, root: Path, *, store: bool = True) -> None:
        self.internet = Pretend()
        transport = httpx.MockTransport(self.internet)
        self.ctx = context(root, transport)
        self.vault = Vault()
        self.downloads = queue(self.ctx)
        self.downloads.keys = Keys(lambda _: self.vault if store else None)
        self.root = root
        if not (root / "forge/pyproject.toml").exists():
            (root / "forge").mkdir(exist_ok=True)
            (root / "forge/pyproject.toml").touch()
            (root / "engine").mkdir(exist_ok=True)
        self.app = page.Databento(
            build_context(project_root=root, testing=True),
            self.downloads,
            transport=transport,
            store=lambda: self.ctx.data,
            wait=0,
        )

    def choice(self, **changes: object) -> databento.Choice:
        values = {
            "dataset": "GLBX.MDP3",
            "data": "trades",
            "name": "es",
            "form": "front",
            "first": FIRST,
            "last": LAST,
        } | changes
        return databento.Choice.model_validate(values)

    def quote(self, **changes: object) -> page.DatabentoQuote:
        return self.app.quote(self.choice(**changes))

    def buy(self, quote: page.DatabentoQuote) -> page.DatabentoOrder:
        order = self.app.buy(page.DatabentoBuy(quote=quote.id, price=quote.price))
        self.app.join()
        return order

    def order(self) -> page.DatabentoOrder:
        return self.app.state().orders[0]

    def key_on_disk(self) -> list[str]:
        return [
            str(path)
            for path in self.root.rglob("*")
            if path.is_file() and KEY.encode() in path.read_bytes()
        ]


def test_see_the_price_buy_once_and_keep_the_files(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    here = Here(tmp_path)
    assert here.app.state().orders == [] and not here.internet.asked

    quote = here.quote()
    assert quote.price == 2.59 and quote.bytes == 1000 and not here.internet.paid
    assert quote.problems == ["2 Mar 2026: degraded"]
    assert any("front contract" in note for note in quote.notes)

    here.buy(quote)
    done = here.order()
    assert done.state == "done" and done.until == "2027-01-27", done.message
    (paid,) = here.internet.paid
    assert paid["symbols"] == "ES.c.0" and paid["stype_in"] == "continuous"
    assert (paid["start"], paid["end"]) == ("2026-03-02", "2026-03-04")
    assert paid["encoding"] == "dbn" and paid["split_duration"] == "day"

    name = here.app.orders.name_of(here.choice())
    raw = here.ctx.data.load(name, "raw")
    kept = [here.ctx.data.location(raw, f) for f in raw.latest.files]
    assert [p.read_bytes() for p in kept] == [here.internet.content(d) for d in (FIRST, LAST)]
    assert (raw.model_extra or {})["schema"] == "trades" and raw.format == "dbn.zst"

    # The same button again, and the same days again, buy nothing.
    again = here.quote()
    assert not again.id and "already" in again.notes[0]
    with pytest.raises(FinThesisError, match="already have"):
        here.buy(quote)
    assert len(here.internet.paid) == 1
    assert not here.key_on_disk() and KEY not in caplog.text
    assert "You paid for this. Until 27 January" in here.app.orders.said_on_delete(
        name, date(2026, 12, 29)
    )


def test_only_the_days_that_are_missing_are_bought(tmp_path: Path) -> None:
    here = Here(tmp_path)
    here.buy(here.quote(first=LAST, last=LAST))
    quote = here.quote(first=date(2026, 3, 1), last=date(2026, 3, 5))
    assert (quote.first, quote.last, quote.later) == (date(2026, 3, 1), FIRST, 1)
    here.buy(quote)
    assert [(p["start"], p["end"]) for p in here.internet.paid] == [
        ("2026-03-03", "2026-03-04"),
        ("2026-03-01", "2026-03-03"),
    ]


@pytest.mark.parametrize(
    ("form", "data", "symbol", "stype"),
    [
        ("one", "trades", "ESH7", "raw_symbol"),
        ("front", "trades", "ESH7.c.0".upper(), "continuous"),
        ("all", "trades", "ESH7.FUT", "parent"),
        ("front", "option-trades", "ESH7.OPT", "parent"),
    ],
)
def test_contracts(tmp_path: Path, form: str, data: str, symbol: str, stype: str) -> None:
    choice = Here(tmp_path).choice(name="esh7", form=form, data=data)
    found, kind = choice.symbols()
    assert (found.upper(), kind) == (symbol.upper(), stype)


def test_an_unknown_name_or_day_has_no_price(tmp_path: Path) -> None:
    here = Here(tmp_path)
    here.internet.unknown = True
    with pytest.raises(FinThesisError, match="knows no"):
        here.quote()
    with pytest.raises(FinThesisError, match="Choose days within"):
        here.quote(first=date(2017, 1, 1), last=date(2017, 1, 1))


@pytest.mark.parametrize("price", [None, "free", -1])
def test_a_price_that_cannot_be_read_sells_nothing(tmp_path: Path, price: object) -> None:
    here = Here(tmp_path)
    here.internet.price = price
    with pytest.raises(FinThesisError, match="price could not be read"):
        here.quote()
    assert not here.internet.paid


def test_a_higher_price_a_limit_and_a_full_disk_stop_the_purchase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    here = Here(tmp_path)
    quote = here.quote()
    here.internet.price = 3.10
    with pytest.raises(FinThesisError, match=r"now about \$3\.10"):
        here.buy(quote)
    # A button that claims to have shown more is not believed.
    with pytest.raises(FinThesisError, match="more than you saw"):
        here.app.buy(page.DatabentoBuy(quote=quote.id, price=100))
    here.internet.price = 2.59
    here.app.orders.set_limit(1.0)
    with pytest.raises(FinThesisError, match="above your limit"):
        here.buy(quote)
    here.app.orders.set_limit(None)
    monkeypatch.setattr(shutil, "disk_usage", full)
    with pytest.raises(FinThesisError, match="free disk space"):
        here.buy(quote)
    assert not here.internet.paid and here.app.orders.all() == []


def test_a_price_of_nothing_can_be_taken(tmp_path: Path) -> None:
    here = Here(tmp_path)
    here.internet.price = 0
    quote = here.quote()
    assert quote.price == 0 and quote.id
    here.buy(quote)
    assert len(here.internet.paid) == 1 and here.order().state == "done"


def test_two_clicks_two_tabs_and_two_studios_pay_once(tmp_path: Path) -> None:
    here = Here(tmp_path)
    here.internet.state = "processing"
    other = Here(tmp_path)
    other.app.transport = here.app.transport
    first, second = here.quote(), other.quote()
    started = threading.Barrier(2)

    def click(one: Here, quote: page.DatabentoQuote) -> None:
        started.wait()
        one.app.buy(page.DatabentoBuy(quote=quote.id, price=quote.price))

    threads = [
        threading.Thread(target=click, args=pair) for pair in ((here, first), (other, second))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(here.internet.paid) == 1 and len(here.app.orders.all()) == 1
    # Other days that overlap an open order are not sold either.
    with pytest.raises(FinThesisError, match="already on order"):
        here.buy(here.quote(first=FIRST, last=FIRST))
    for one in (here, other):
        for order in one.app.orders.all():
            one.app.stop(order.id)
        one.app.join()
    assert len(here.internet.paid) == 1


def test_a_lost_answer_is_looked_up_and_never_sent_again(tmp_path: Path) -> None:
    here = Here(tmp_path)
    here.internet.submit = "lost"
    here.buy(here.quote())
    assert here.order().state == "done", here.order().message
    assert len(here.internet.paid) == 1
    assert sum(r.url.path.endswith("submit_job") for r in here.internet.asked) == 1


def test_an_answer_that_stays_unclear_blocks_a_second_purchase(tmp_path: Path) -> None:
    here = Here(tmp_path)
    here.internet.submit = "nothing"
    quote = here.quote()
    order = here.buy(quote)
    assert order.state == "unclear" and "Look at your downloads page" not in KEY
    here.internet.submit = "ok"
    assert here.buy(here.quote()).id == order.id
    here.app.resume(order.id)
    here.app.join()
    assert sum(r.url.path.endswith("submit_job") for r in here.internet.asked) == 1
    # Only the person, having looked, can set it aside.
    here.app.orders.dismiss(order.id)
    here.buy(here.quote())
    assert len(here.internet.paid) == 1


@pytest.mark.parametrize("answer", ["refused", "busy"])
def test_an_order_that_is_not_accepted_says_nothing_was_bought(tmp_path: Path, answer: str) -> None:
    here = Here(tmp_path)
    here.internet.submit = answer
    order = here.buy(here.quote())
    assert order.state == "failed" and "Nothing was bought" in order.message
    assert KEY not in order.message and not here.internet.paid
    assert sum(r.url.path.endswith("submit_job") for r in here.internet.asked) == 1


def test_a_restart_waits_for_continue_and_downloads_free(tmp_path: Path) -> None:
    here = Here(tmp_path)
    here.internet.state = "processing"
    quote = here.quote()
    order = here.app.buy(page.DatabentoBuy(quote=quote.id, price=quote.price))
    here.app.stop(order.id)
    here.app.join()
    assert "already paid" in here.order().message

    later = Here(tmp_path)
    later.internet.paid = here.internet.paid
    # Studio started again: nothing is asked until Continue.
    assert later.app.state().orders[0].state == "ordered" and not later.internet.asked
    later.internet.broken = True
    later.app.resume(order.id)
    later.app.join()
    assert "broke off" in later.order().message
    later.app.resume(order.id)
    later.app.join()
    assert later.order().state == "done", later.order().message
    assert any(r.headers.get("range") for r in later.internet.asked)
    assert len(later.internet.paid) == 1


def test_a_wrong_fingerprint_and_an_expired_order(tmp_path: Path) -> None:
    here = Here(tmp_path)
    here.internet.wrong = True
    order = here.buy(here.quote())
    assert "fingerprint" in here.order().message and here.order().state == "downloading"
    assert not list(here.app.orders.folder.rglob("*.dbn.zst"))
    here.internet.state = "expired"
    here.app.resume(order.id)
    here.app.join()
    assert here.order().state == "failed" and "cost again" in here.order().message


def test_a_removed_or_missing_key(tmp_path: Path) -> None:
    here = Here(tmp_path)
    quote = here.quote()
    here.vault.value = None
    with pytest.raises(FinThesisError, match="Connect Databento first"):
        here.buy(quote)
    assert not here.app.state().connected and not here.internet.paid
    # Without a password store the key lasts until Studio closes.
    bare = Here(tmp_path, store=False)
    bare.downloads.keys.save("databento", KEY)
    assert bare.app.state().connected and not bare.key_on_disk()


def test_an_unreadable_list_of_orders_sells_nothing(tmp_path: Path) -> None:
    here = Here(tmp_path)
    quote = here.quote()
    (here.app.orders.folder / "orders.json").write_text("{broken")
    with pytest.raises(FinThesisError, match="Nothing can be bought"):
        here.buy(quote)
    assert not here.internet.paid


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_the_notebook_reads_one_day_without_a_key(tmp_path: Path, editor: str) -> None:
    here = Here(tmp_path)
    here.buy(here.quote())
    name = here.app.orders.name_of(here.choice())
    source = notebook.Source(
        here.choice().target(), here.ctx.data.folder("raw", name), FIRST, LAST, "trades"
    )
    text = notebook.content(editor, [source])  # pyright: ignore[reportArgumentType]
    assert KEY not in text and "Historical(" not in text and "degraded" in text

    # A stand-in for Databento's package: it says which files were opened.
    stub = tmp_path / "stub"
    (stub / "databento").mkdir(parents=True)
    (stub / "databento/__init__.py").write_text(
        "import pandas as pd\n"
        "class DBNStore:\n"
        "    def __init__(self, path): self.path = path\n"
        "    @classmethod\n"
        "    def from_file(cls, path): return cls(path)\n"
        "    def to_df(self): return pd.DataFrame({'file': [str(self.path)]})\n"
    )
    (stub / "matplotlib.py").write_text("")
    pytest.importorskip("pandas")
    if editor == "jupyter":
        cells = json.loads(text)["cells"]
        code = "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code")
        code += "\nprint(databento_1.file.tolist())"
    else:
        code = text + "\nprint(app.run()[1]['databento_1'].file.tolist())"
    book = tmp_path / "book.py"
    book.write_text(f"import sys\nsys.path.insert(0, {str(stub)!r})\n{code}\n")
    ran = subprocess.run([sys.executable, str(book)], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
    assert f"{FIRST:%Y%m%d}" in ran.stdout and f"{LAST:%Y%m%d}" not in ran.stdout
    cell, variable, _ = notebook.loader(source, "")
    compile(cell, "cell", "exec")
    assert variable == "databento_1" and engine.KEEP_FREE


@pytest.mark.anyio
async def test_the_routes(tmp_path: Path) -> None:
    here = Here(tmp_path)
    app = FastAPI()
    app.include_router(page.router(here.app))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://studio"
    ) as api:
        assert (await api.get("/databento")).json()["connected"]
        assert not here.internet.asked
        markets = (await api.post("/databento/markets")).json()["markets"]
        assert markets[0] == {"code": "GLBX.MDP3", "name": "US futures (CME)"}
        dates = await api.post("/databento/market", json={"dataset": "GLBX.MDP3"})
        assert dates.json()["last"] == "2026-12-28"
        asked = here.choice().model_dump(mode="json")
        quote = (await api.post("/databento/quote", json=asked)).json()
        assert quote["price"] == 2.59 and not here.internet.paid
        bought = await api.post("/databento/buy", json={"quote": quote["id"], "price": 2.59})
        assert bought.status_code == 200 and len(here.internet.paid) == 1
        here.app.join()
        unknown = await api.post("/databento/buy", json={"quote": "no", "price": 1})
        assert unknown.status_code == 409 and "Nothing was bought" in unknown.text
        assert KEY not in (await api.get("/databento")).text
