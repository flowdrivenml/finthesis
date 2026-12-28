"""The OpenBB notebooks: the code written, and the list read from the package."""

import datetime as dt
import json
from pathlib import Path

import pytest

from forge.getdata import catalogue, openbb
from forge.shared.errors import FinThesisError
from forge.studio.get_data import find_data

FILLED = openbb.TopicValues(symbol="AAPL", code="CFTC_133741")


def test_every_topic_writes_a_notebook_that_compiles() -> None:
    for topic in catalogue.load().topics:
        for source in topic.sources:
            text = openbb.code(topic, source, FILLED)
            compile(text, source.call, "exec")
            assert f"obb.{source.call}(" in text
            assert (topic.note or "") in text
            said = "This table does not say when it was published." in text
            assert said != bool(source.published)


def test_statements_are_as_first_reported_and_dates_only_when_used() -> None:
    topics = {topic.id: topic for topic in catalogue.load().topics}
    values = openbb.TopicValues.model_validate({"symbol": "AAPL", "start": "2026-01-01"})
    assert "pit_mode=True" in openbb.code(
        topics["statements"], topics["statements"].sources[0], values
    )
    text = openbb.code(topics["statements"], topics["statements"].sources[0], values)
    assert "start_date" not in text
    assert "start_date='2026-01-01'" in openbb.code(
        topics["rates"], topics["rates"].sources[0], values
    )


def test_a_value_cannot_break_out_of_the_code() -> None:
    with pytest.raises(ValueError):
        openbb.TopicValues(symbol="A') or __import__('os")
    topic = catalogue.load().topics[0]
    with pytest.raises(FinThesisError, match="symbol"):
        openbb.code(topic, topic.sources[0], openbb.TopicValues())


def test_the_list_of_calls_is_read_from_the_file(tmp_path: Path) -> None:
    file = tmp_path / "reference.json"
    required = {"name": "symbol", "optional": False}
    file.write_text(
        json.dumps(
            {
                "paths": {
                    "/sec/form_13f": {
                        "description": "Fund holdings.\nMore.",
                        "parameters": {"standard": [required, {"name": "date", "optional": True}]},
                    },
                    "/bad path;": {"description": "not a call"},
                }
            }
        )
    )
    calls = openbb._reference(file, 1)  # pyright: ignore[reportPrivateUsage]
    (found,) = openbb.search(calls, "fund holdings")
    assert (found.call, found.required) == ("sec.form_13f", ["symbol"])
    assert openbb.search(calls, "nothing like it") == []
    text = openbb.any_code(found.call, found.required)
    compile(text, "any", "exec")
    assert 'symbol=""' in text


def test_find_data_fills_in_get_data() -> None:
    row: dict[str, object] = {
        "exchange": "binance",
        "type": "perpetual",
        "base": "BTC",
        "quote": "USDT",
        "settle": "USDT",
        "expires": None,
    }
    assert find_data(row) == "/get-data?kind=trades&i=BTC%7CUSDT%7Cperpetual%7CUSDT%7C"
    okx = {**row, "exchange": "okx", "type": "option", "expires": dt.datetime(2027, 3, 26)}
    assert find_data(okx).startswith("/get-data?kind=option-trades&i=BTC%7C")
    assert find_data(okx).endswith("20270326")
    # No download for these, so the older button stays.
    assert find_data({**okx, "exchange": "bybit"}) == ""
    assert find_data({**row, "exchange": "kucoin"}) == ""


def test_a_new_installation_says_to_run_a_notebook_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/reference.json").write_text('{"openbb": "core"}')

    def site(paths: object, environment: str) -> Path:
        return tmp_path

    monkeypatch.setattr(openbb, "_site", site)
    with pytest.raises(FinThesisError, match="Run one OpenBB notebook first"):
        openbb.calls(None, "x")  # type: ignore[arg-type]
