"""The Standard format tab: what is ready comes from the programs, never from a list."""

import json
import os
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from forge.datastore.formats import formats
from forge.getdata import alpaca, catalogue
from forge.startup.context import ApplicationContext
from forge.studio import adapters, standard_page
from forge.studio.standard_page import StandardTable, offered, plan, table
from forge.tests.integration.test_studio_my_rows import context

__all__ = ["context"]

FAKE = Path(__file__).with_name("standard_program.py")


@pytest.fixture
def program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The real program when it is named, and otherwise its stand-in."""
    if real := os.environ.get("FINTHESIS_ADAPTERS_TEST"):
        monkeypatch.setenv("FINTHESIS_ADAPTERS", real)
        return Path(real)
    return says(tmp_path, monkeypatch, "")


def says(folder: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> Path:
    path = folder / "program"
    path.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{FAKE}' '{folder}' \"$@\"\n")
    path.chmod(0o755)
    if text:
        (folder / "says").write_text(text)
    monkeypatch.setenv("FINTHESIS_ADAPTERS", str(path))
    return path


def states(found: StandardTable) -> dict[str, str]:
    return {f"{cell.source}/{row.id}": cell.state for row in found.rows for cell in row.cells}


def test_the_table_as_it_is(context: ApplicationContext, program: Path) -> None:
    found = table(adapters.standard(context))
    every = states(found)
    assert [one.name for one in found.sources] == ["Binance", "Bybit", "OKX", "Alpaca", "Databento"]
    assert every["binance/trades"] == "ready"
    assert [box for box, state in every.items() if state == "next"] == [
        "binance/bars",
        "bybit/bars",
    ]
    assert every["bybit/trades"] == every["bybit/order-book"] == "ready"
    assert every["binance/order-book"] == every["alpaca/funding"] == "none"
    # It works, and nobody has checked it with a real answer yet.
    assert every["alpaca/bars"] == "unchecked"
    trades = next(row for row in found.rows if row.id == "trades")
    assert (trades.cells[0].event_time, trades.cells[0].receive_time) == (True, False)
    assert trades.cells[0].path == "/get-data?kind=trades&at=binance"


def test_the_plan_is_true(context: ApplicationContext, program: Path) -> None:
    """Nothing planned is ready already, and every source offers what is planned."""
    converts = [*adapters.standard(context).says().converts, *alpaca.CONVERTS]
    assert sum(len(row.next) for row in plan().rows) <= 2
    for row in plan().rows:
        coming = [*row.next, *row.planned]
        assert len(coming) == len(set(coming)), row.id
        for source in coming:
            assert source in standard_page.SOURCES
            assert offered(row.id, source), f"{source} does not offer {row.id}"
            assert not standard_page.says(row, source, converts), f"{source} {row.id} is ready"
        # And no box is without an answer.
        for source in standard_page.SOURCES:
            if offered(row.id, source) and source not in coming:
                assert standard_page.says(row, source, converts), f"{source} {row.id}"


@pytest.mark.parametrize(
    ("text", "state"), [(None, "missing"), ("nonsense", "old"), ("[]", "old"), ("formats", "old")]
)
def test_without_a_fitting_program_nothing_is_ready(
    context: ApplicationContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str | None,
    state: str,
) -> None:
    path = says(tmp_path, monkeypatch, text or "")
    if text is None:
        path.unlink()
    found = table(adapters.standard(context))
    every = states(found)
    assert found.program == state
    assert every["binance/trades"] == "program" and "ready" not in every.values()


def test_what_a_program_never_checked_is_not_ready(
    context: ApplicationContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    offer = {"source": "bybit", "data": "funding", "format": "funding", "markets": ["linear"]}
    offer |= {"event_time": True, "receive_time": False, "size": 1}
    versions = {name: one.version for name, one in formats().items()}
    answer = {"program": "finthesis-adapters", "formats": versions, "converts": [offer]}
    says(tmp_path, monkeypatch, json.dumps(answer))
    assert states(table(adapters.standard(context)))["bybit/funding"] == "unchecked"
    answer["converts"] = [offer | {"confirmed": "2026-12-31"}]
    (tmp_path / "says").write_text(json.dumps(answer))
    # A program is asked again only when it has changed.
    (tmp_path / "program").write_text((tmp_path / "program").read_text() + "\n")
    assert states(table(adapters.standard(context)))["bybit/funding"] == "ready"


def test_sources_that_are_switched_off_are_not_there(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(standard_page, "is_off", "okx".__eq__)
    found = table(adapters.standard(context))
    assert "okx" not in json.dumps(found.model_dump())
    assert not any(row.startswith("deribit") for row in states(found))
    assert catalogue.load().kinds


def test_every_column_has_plain_words() -> None:
    shown = standard_page.shown()
    assert [one.id for one in shown] == list(formats())
    for one in shown:
        assert one.name != one.id
        assert [column.name for column in one.columns] == list(formats()[one.id].columns)
        assert all(column.means for column in one.columns), one.id


def plain(value: object) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)


def test_bybits_example_follows_the_rules_of_the_format() -> None:
    """Its converter is not built yet, so the rules are applied here by hand."""
    example = next(one for one in plan().examples if one.source == "bybit")
    sent, made = dict(example.original), dict(example.standard)
    assert list(sent) == ["timestamp", "side", "size", "price", "trdMatchID"]
    millis = Decimal(sent["timestamp"]) * 1000
    assert millis == int(millis)
    expected = {
        "event_time": plain(datetime.fromtimestamp(int(millis) / 1000, UTC)),
        "trade_id": sent["trdMatchID"],
        "side": sent["side"].lower(),
        "price": plain(Decimal(sent["price"])),
        "size": plain(Decimal(sent["size"])),
        "size_unit": "base",
    }
    assert made == expected
    spec = formats()["trades"]
    assert made["side"] in spec.values["side"] and set(made) <= set(spec.columns)
    # Every other column may be empty, or is our own name of the market.
    left = {name for name, kind in spec.columns.items() if not kind.endswith("?")} - set(made)
    assert left == {"market"}


def test_binances_example_follows_the_rules_of_the_format() -> None:
    example = next(one for one in plan().examples if one.source == "binance")
    sent, made = dict(example.original), dict(example.standard)
    assert made == {
        "event_time": plain(datetime.fromtimestamp(int(sent["time"]) / 1000, UTC)),
        "trade_id": sent["id"],
        # The buyer was waiting, so the seller started the trade.
        "side": {"true": "sell", "false": "buy"}[sent["is_buyer_maker"]],
        "price": plain(Decimal(sent["price"])),
        "size": plain(Decimal(sent["qty"])),
        "size_unit": "base",
    }


@pytest.mark.skipif("FINTHESIS_ADAPTERS_TEST" not in os.environ, reason="needs the real program")
def test_binances_example_is_what_the_real_program_makes(tmp_path: Path) -> None:
    import hashlib
    import subprocess
    import zipfile

    example = next(one for one in plan().examples if one.source == "binance")
    name = "BTCUSDT-trades-2025-12-29"
    path = tmp_path / f"{name}.zip"
    with zipfile.ZipFile(path, "w") as packed:
        heads, values = zip(*example.original, strict=True)
        packed.writestr(f"{name}.csv", f"{','.join(heads)}\n{','.join(values)}\n")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    file = {"path": str(path), "bytes": path.stat().st_size, "fingerprint": "sha256:" + digest}
    market = {"id": "binance:linear:BTCUSDT", "symbol": "BTCUSDT", "instrument": "perpetual"}
    document = {"kind": "raw", "name": "x", "type": "trades", "source": "binance"}
    document |= {"markets": [market], "versions": [{"version": 1, "files": [file]}]}
    (tmp_path / "dataset.json").write_text(json.dumps(document))
    real = os.environ["FINTHESIS_ADAPTERS_TEST"]
    subprocess.run([real, "convert", tmp_path, f"--out={tmp_path / 'out'}"], check=True)
    (made,) = (tmp_path / "out").rglob("*.parquet")
    row = pl.read_parquet(made).row(0, named=True)
    assert {key: plain(row[key]) for key, _ in example.standard} == dict(example.standard)
