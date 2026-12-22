import tomllib
from types import SimpleNamespace

import pytest

from forge.studio.operation_recipes import MAX_FIELDS, form

HEADER = 'version = 1\n[interval]\nstart = "2026-12-01T00:00:00Z"\nend = "2026-12-22T00:00:00Z"\n'


def request(symbol: str, data_type: str, exchange: str = "bybit") -> str:
    return (
        f'[[requests]]\nexchange = "{exchange}"\ninstrument_type = "perpetual"\n'
        f'market_category = "linear"\ndata_type = "{data_type}"\n'
        f'scope = {{ kind = "instrument", identifier = "{symbol}" }}\n'
    )


def recipe(instruments: int, types: tuple[str, ...]) -> str:
    return HEADER + "".join(
        request(f"C{i}USDT", kind, ("bybit", "binance")[i % 2])
        for i in range(instruments)
        for kind in types
    )


@pytest.mark.parametrize(
    ("instruments", "types"),
    [
        (1, ("trades",)),
        (1, ("trades", "order_book_l2")),
        (6, ("trades", "order_book_l2")),
        (20, ("trades", "order_book_l2")),
        (300, ("trades", "order_book_l2")),
    ],
)
def test_every_request_is_described(instruments: int, types: tuple[str, ...]) -> None:
    text = recipe(instruments, types)
    result = form(text, {})
    requests = result["requests"]
    assert isinstance(requests, list)
    assert [(item["identifier"], item["data_type"], item["exchange"]) for item in requests] == [
        (item["scope"]["identifier"], item["data_type"], item["exchange"])
        for item in tomllib.loads(text)["requests"]
    ]
    assert result["omittedFields"] == 0


def test_response_describes_the_edited_document() -> None:
    added = SimpleNamespace(
        exchange="bybit",
        instrument_type="perpetual",
        market_category="linear",
        identifier="NEWUSDT",
        data_type="trades",
    )
    result = form(recipe(6, ("trades", "order_book_l2")), {}, added)
    requests = result["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 13 and requests[-1]["identifier"] == "NEWUSDT"
    removed = form(str(result["text"]), {}, remove=[13])
    assert isinstance(removed["requests"], list) and len(removed["requests"]) == 12


def test_edits_beyond_the_listed_fields_still_apply() -> None:
    text = recipe(40, ("trades",))
    result = form(text, {"requests.40.scope.identifier": "LASTUSDT"})
    assert tomllib.loads(str(result["text"]))["requests"][39]["scope"]["identifier"] == "LASTUSDT"


def test_appended_instrument_never_inherits_another_scope_kind() -> None:
    added = SimpleNamespace(
        exchange="bybit",
        instrument_type="perpetual",
        market_category="linear",
        identifier="ETHUSDT",
        data_type="trades",
    )
    base_coin = HEADER + request("BTC", "trades").replace(
        'kind = "instrument"', 'kind = "base_coin"'
    )
    for text in (base_coin, HEADER):
        edited = tomllib.loads(str(form(text, {}, added)["text"]))
        assert edited["requests"][-1]["scope"] == {"kind": "instrument", "identifier": "ETHUSDT"}


def test_omitted_generic_fields_are_counted() -> None:
    text = HEADER + "".join(f"[[inputs]]\ninstrument = 'I{i}'\n" for i in range(MAX_FIELDS))
    result = form(text, {})
    assert result["omittedFields"] == 2
