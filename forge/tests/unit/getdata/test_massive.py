"""Massive with a pretend server: invented prices and an invented key."""

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from forge.getdata import engine
from forge.getdata.more import delete, massive, rules
from forge.getdata.more.base import Context
from forge.getdata.targets import SourceTarget
from forge.shared.errors import FinThesisError

from .more_sources import context, job, queue, run

KEY = "invented-massive-key"
STOCK = SourceTarget(source="massive", type="stock", symbol="AAPL", base="AAPL", quote="USD")
MARCH_2 = date(2026, 3, 2)
NEW_YORK = ZoneInfo("America/New_York")


def at_ten(day: date) -> int:
    """Ten in the morning in New York, or from 7 December 2026 the night before."""
    night = day >= date(2026, 12, 7)
    moment = datetime.combine(day - timedelta(days=night), time(21 if night else 10), NEW_YORK)
    return int(moment.timestamp()) * 10**9


class Massive:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status = 200
        self.pages = 1
        self.next_host = "api.massive.com"
        self.empty = False
        self.waits = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.host == "api.massive.com" and "apiKey" not in str(request.url)
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(401, json={"status": "ERROR"})
        if self.waits:
            self.waits -= 1
            return httpx.Response(429, headers={"Retry-After": "0"})
        if self.status != 200:
            return httpx.Response(self.status, json={"status": "NOT_AUTHORIZED"})
        path = request.url.path
        if path == "/v3/reference/tickers":
            found = [{"ticker": "AAPL", "name": "Invented Fruit Inc."}]
            return httpx.Response(200, json={"status": "OK", "results": found})
        page = int(request.url.params.get("cursor", "1"))
        if path.startswith("/v3/trades/"):
            day = date.fromisoformat(request.url.params.get("timestamp", "2026-03-02"))
            at = at_ten(day) + page
            results = [{"sip_timestamp": at, "price": 10.5, "size": 3, "sequence_number": page}]
        else:
            _, start, end = path.rsplit("/", 2)
            results = []
            day = date.fromisoformat(start)
            while day <= date.fromisoformat(end):
                at = at_ten(day) + page * 60 * 10**9
                price = 10.0 if request.url.params["adjusted"] == "false" else 5.0
                results.append(
                    {"t": at // 10**6, "o": price, "h": price, "l": price, "c": price, "v": 100}
                )
                day += timedelta(days=1)
        said: dict[str, object] = {"status": "OK", "results": [] if self.empty else results}
        if page < self.pages:
            said["next_url"] = (
                f"https://{self.next_host}{path}?cursor={page + 1}&apiKey=leaked"
                f"&adjusted={request.url.params.get('adjusted', 'false')}"
            )
        return httpx.Response(200, json=said)


def ready(root: Path, server: Massive, **more: object) -> Context:
    ctx = context(root, httpx.MockTransport(server), **{"key": KEY, **more})
    rules.accept(ctx.downloads, massive.RULES, massive.RULES.version)
    return ctx


def everywhere(root: Path) -> bytes:
    return b"".join(p.read_bytes() for p in root.rglob("*") if p.is_file())


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(massive, "PACE", 1000.0)


def test_without_the_rules_nothing_is_asked(tmp_path: Path) -> None:
    server = Massive()
    ctx = context(tmp_path, httpx.MockTransport(server), key=KEY)
    with pytest.raises(FinThesisError, match="accept the rules"):
        run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    downloads = queue(ctx)
    downloads.keys.save("massive", KEY)
    started = downloads.add(job(STOCK, "bars-1d", MARCH_2, MARCH_2))
    downloads.wait()
    assert downloads.jobs()[0].state == "failed"
    downloads.resume(started.id, confirmed=True)
    downloads.wait()
    assert not server.requests


def test_a_changed_text_and_a_withdrawn_yes_ask_again(tmp_path: Path) -> None:
    server = Massive()
    ctx = ready(tmp_path, server)
    changed = massive.RULES.model_copy(update={"lines": ["Another rule."]})
    assert rules.accepted(ctx.downloads, massive.RULES)
    assert rules.accepted(ctx.downloads, changed) is None
    with pytest.raises(FinThesisError, match="changed"):
        rules.accept(ctx.downloads, changed, massive.RULES.version)
    rules.withdraw(ctx.downloads, massive.RULES)
    with pytest.raises(FinThesisError, match="accept the rules"):
        run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    assert not server.requests


def test_bars_page_stay_as_sent_and_only_missing_days_are_asked(tmp_path: Path) -> None:
    server = Massive()
    server.pages = 3
    ctx = ready(tmp_path, server)
    done = run(ctx, STOCK, "bars-1m", MARCH_2, MARCH_2 + timedelta(days=1))
    assert done.days == 2 and len(server.requests) == 3
    assert server.requests[0].url.params["adjusted"] == "false"
    name = STOCK.dataset("bars-1m")
    files = engine.held_files(ctx.data, name)
    # A key in a next address is taken off before it is asked or noted.
    assert len(files) == 3 and all("leaked" not in str(f["url"]) for f in files)
    server.requests.clear()
    run(ctx, STOCK, "bars-1m", MARCH_2, MARCH_2 + timedelta(days=2))
    assert [r.url.path.rsplit("/", 2)[1] for r in server.requests] == ["2026-03-04"] * 3


def test_split_adjusted_bars_are_a_dataset_of_their_own(tmp_path: Path) -> None:
    server = Massive()
    ctx = ready(tmp_path, server)
    run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    done = run(ctx, STOCK, "bars-1d-split", MARCH_2, MARCH_2)
    assert done.dataset == "massive/aapl/bars-1d-split-2026-03-02-2026-03-02"
    assert server.requests[-1].url.params["adjusted"] == "true"
    for name, price in (("massive/aapl/bars-1d", 10.0), (done.dataset, 5.0)):
        (file,) = engine.held_files(ctx.data, name)
        assert json.loads(Path(str(file["path"])).read_bytes())["results"][0]["c"] == price


def test_a_next_page_elsewhere_never_gets_the_key(tmp_path: Path) -> None:
    server = Massive()
    server.pages, server.next_host = 2, "elsewhere.example"
    ctx = ready(tmp_path, server)
    with pytest.raises(FinThesisError, match="somewhere else"):
        run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    assert len(server.requests) == 1
    # Half an answer is not kept as days that are here.
    assert not massive.held(ctx, STOCK.dataset("bars-1d"))


@pytest.mark.parametrize(
    ("status", "key", "said"),
    [
        (200, "wrong-invented-key", "did not accept your key"),
        (403, KEY, "plan may not include this, or the day isn't ready"),
    ],
)
def test_refusals_are_said_without_the_key(
    tmp_path: Path, status: int, key: str, said: str
) -> None:
    server = Massive()
    server.status = status
    ctx = ready(tmp_path, server, key=key)
    with pytest.raises(FinThesisError, match=said) as error:
        run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    assert key not in str(error.value) and key.encode() not in everywhere(tmp_path)


def test_it_waits_at_the_free_limit(tmp_path: Path) -> None:
    server = Massive()
    server.waits = 2
    done = run(ready(tmp_path, server), STOCK, "bars-1d", MARCH_2, MARCH_2)
    assert done.days == 1 and len(server.requests) == 3


def test_a_day_that_is_not_ready_is_asked_again(tmp_path: Path) -> None:
    server = Massive()
    server.empty = True
    ctx = ready(tmp_path, server)
    run(ctx, STOCK, "bars-1d", date(2026, 3, 9), date(2026, 3, 9))
    assert not massive.held(ctx, STOCK.dataset("bars-1d"))
    # An old day without a trade is complete.
    run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    assert massive.held(ctx, STOCK.dataset("bars-1d")) == {MARCH_2}


def test_the_plan_asks_nothing_and_says_how_long_the_free_plan_takes(tmp_path: Path) -> None:
    server = Massive()
    ctx = ready(tmp_path, server)
    import asyncio

    plan = asyncio.run(massive.plan(ctx, [STOCK], "trades", date(2026, 1, 1), date(2026, 1, 30)))
    assert plan.files == 30 and "5 a minute, that is about 5 minutes" in plan.notes[0]
    assert not server.requests


def test_delete_everything_takes_only_massive(tmp_path: Path) -> None:
    server = Massive()
    ctx = ready(tmp_path, server)
    run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    run(ctx, STOCK, "trades", MARCH_2, MARCH_2)
    own = ctx.data_root / "mine.csv"
    own.write_text("a\n1\n")
    ctx.data.add(own, name="mine/prices", type="bars", origin="mine", copy=True)
    notebook = tmp_path / "notebook.py"
    notebook.write_text("# mine\n")
    # A half download and a stray file of a stopped deletion go too.
    stray = ctx.data.folder("canonical", "massive") / "aapl" / "left.json"
    stray.parent.mkdir(parents=True)
    stray.write_text("{}")

    said = delete.everything(ctx.data, ctx.data_root, ctx.folder, "massive")
    assert said.datasets == ["massive/aapl/bars-1d", "massive/aapl/trades"]
    assert said.files == 3 and said.bytes > 0
    delete.delete(ctx.data, ctx.data_root, ctx.folder, "massive")
    assert [e.name for e in ctx.data.entries()] == ["mine/prices"]
    assert own.is_file() and notebook.is_file() and not stray.exists()
    assert not (ctx.downloads / "massive").exists()
    # The yes stays, and doing it again does no harm.
    assert rules.accepted(ctx.downloads, massive.RULES)
    assert delete.delete(ctx.data, ctx.data_root, ctx.folder, "massive").files == 0


def test_a_stop_halfway_can_be_finished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server = Massive()
    ctx = ready(tmp_path, server)
    run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    run(ctx, STOCK, "trades", MARCH_2, MARCH_2)
    real, calls = ctx.data.delete, list[str]()

    def stops(name: str, kind: str, inside: Path) -> int:
        calls.append(name)
        if len(calls) == 2:
            raise OSError("stopped")
        return real(name, kind, inside)

    monkeypatch.setattr(ctx.data, "delete", stops)
    with pytest.raises(OSError, match="stopped"):
        delete.delete(ctx.data, ctx.data_root, ctx.folder, "massive")
    monkeypatch.setattr(ctx.data, "delete", real)
    delete.delete(ctx.data, ctx.data_root, ctx.folder, "massive")
    assert not ctx.data.entries() and not (ctx.downloads / "massive").exists()
