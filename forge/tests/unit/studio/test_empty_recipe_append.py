"""Regression: appending the first request to an empty recipe draft."""

import tomlkit
import pytest
from fastapi import HTTPException

from forge.studio.operation_recipes import _append_request, form
from forge.studio.operations import AppendRequest

EMPTY = 'version = 1\n[interval]\nstart = "2026-01-01T00:00:00Z"\nend = "2026-01-02T00:00:00Z"\n'


def append(**kw):
    base = dict(
        exchange="bybit", instrument_type="perpetual", market_category="linear",
        identifier="BTCUSDT", data_type="trades",
    )
    base.update(kw)
    return AppendRequest(**base)


def test_first_request_into_empty_recipe():
    doc = tomlkit.parse(EMPTY)
    assert _append_request(doc, append()) is True
    assert len(doc["requests"]) == 1
    assert doc["requests"][0]["scope"]["identifier"] == "BTCUSDT"
    assert doc["requests"][0]["data_type"] == "trades"


def test_second_request_and_depth_into_empty_recipe():
    doc = tomlkit.parse(EMPTY)
    _append_request(doc, append())
    _append_request(doc, append(identifier="ETHUSDT"))
    _append_request(doc, append(data_type="order_book_l2"))
    assert len(doc["requests"]) == 3


def test_form_append_to_empty_preserves_interval():
    result = form(EMPTY, {}, append=append())
    assert "BTCUSDT" in result["text"]
    assert 'start = "2026-01-01T00:00:00Z"' in result["text"]


def test_duplicate_first_request_rejected():
    doc = tomlkit.parse(EMPTY)
    _append_request(doc, append())
    with pytest.raises(HTTPException):
        _append_request(doc, append())
