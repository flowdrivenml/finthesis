"""Configuration-only canonical schema and profile validation without an Engine."""

import re
from pathlib import Path
from typing import cast

import pytest

from forge.canonical import profiles, service
from forge.shared.errors import FinThesisError

ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "docs/content/examples/canonical-schemas"


def test_builtin_schema_descriptors_are_read_only_and_reserved() -> None:
    builtins = service.builtin_schemas()
    assert [item.id for item in builtins] == ["trade", "l2_level_update"]
    for item in builtins:
        payload = item.as_dict()
        assert payload["builtin"] is True
        assert payload["editable"] is False
        columns = cast(list[dict[str, object]], payload["columns"])
        names = [column["name"] for column in columns]
        for envelope in service.ENVELOPE_FIELD_NAMES:
            assert envelope in names
        assert service.builtin_schema(item.id) is item


def test_new_template_and_duplicate_preserve_declared_fields() -> None:
    template = service.new_template("funding_rate", 2)
    assert 'id = "funding_rate"' in template
    assert "version = 2" in template

    duplicated = service.duplicate_schema(template, "funding_rate_extended", 3)
    assert 'id = "funding_rate_extended"' in duplicated
    assert "version = 3" in duplicated
    assert 'name = "value"' in duplicated
    with pytest.raises(FinThesisError):
        service.new_template("Bad-Id")


def test_example_profiles_parse_and_keep_the_target_schema() -> None:
    bybit = service.parse_profile(
        (EXAMPLES / "bybit.perpetual.linear.funding_rate.toml").read_text(encoding="utf-8")
    )
    binance = service.parse_profile(
        (EXAMPLES / "binance.perpetual.linear.funding_rate.toml").read_text(encoding="utf-8")
    )
    assert bybit["id"] != binance["id"]
    assert bybit["schema_id"] == binance["schema_id"] == "funding_rate"
    assert bybit["schema_version"] == binance["schema_version"] == 1
    assert bybit["source"]["format"] == "csv"
    assert binance["source"]["format"] == "jsonl"
    assert bybit["mapping"]["next_funding_timestamp_ns"]["encoding"] == "milliseconds"
    assert binance["mapping"]["next_funding_timestamp_ns"]["encoding"] == "iso8601_nanoseconds"
    assert bybit["mapping"]["event_timestamp_ns"] == {"source": "fundingTime"}

    open_interest = service.parse_profile(
        (EXAMPLES / "bybit.perpetual.linear.open_interest.toml").read_text(encoding="utf-8")
    )
    assert open_interest["mapping"]["quantity_unit"] == {"constant": "contracts"}
    assert open_interest["mapping"]["open_interest"] == {"position": 1}

    liquidation = service.parse_profile(
        (EXAMPLES / "bybit.perpetual.linear.liquidation.toml").read_text(encoding="utf-8")
    )
    assert liquidation["mapping"]["side"]["conversion"] == "map"
    assert liquidation["mapping"]["quantity"]["multiplier"] == "0.01"


def profile_document(**overrides: object) -> dict[str, object]:
    document: dict[str, object] = {
        "schema_version": 2,
        "kind": "canonical_profile",
        "id": "bybit.perpetual.linear.funding_rate",
        "format_code": "bybit-funding-rate-v1",
        "exchange": "bybit",
        "instrument_type": "perpetual",
        "market_category": "linear",
        "source": {"container": "plain", "format": "csv", "header": True},
        "normalization": {
            "target": "custom",
            "canonical_schema": "funding_rate@1",
            "timestamp_encoding": "milliseconds",
            "mapping": {"event_timestamp_ns": "fundingTime"},
        },
    }
    document.update(overrides)
    return document


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"id": "bybit.spot.funding_rate"}, "Profile ID must be"),
        ({"id": "bybit.perpetual.linear.open_interest"}, "targets canonical schema"),
        ({"exchange": "binance"}, "contradicts its namespaced ID"),
        ({"schema_version": 1}, "schema_version = 2"),
        ({"kind": "profile"}, "canonical_profile"),
        (
            {"source": {"container": "plain", "format": "jsonl", "header": True}},
            "JSONL sources do not accept",
        ),
        ({"source": {"container": "plain", "format": "csv"}}, "source.header"),
        (
            {"source": {"container": "plain", "format": "csv", "header": True, "delimiter": ",,"}},
            "single ASCII",
        ),
        (
            {"source": {"container": "plain", "format": "csv", "header": True, "extra": 1}},
            "Unknown profile source keys",
        ),
        (
            {
                "normalization": {
                    "target": "trade",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {"event_timestamp_ns": "ts"},
                }
            },
            'target = "custom"',
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {"event_timestamp_ns": "ts"},
                }
            },
            "pin an explicit schema version",
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "fortnights",
                    "mapping": {"event_timestamp_ns": "ts"},
                }
            },
            "timestamp_encoding",
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {},
                }
            },
            "non-empty [normalization.mapping]",
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {"funding_rate": {"position": 1, "source": "rate"}},
                }
            },
            "exactly one of source, position or constant",
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {"funding_rate": {"source": "rate", "conversion": "map"}},
                }
            },
            "map conversion requires values",
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {"funding_rate": {"source": "rate", "values": {"a": "b"}}},
                }
            },
            'values require conversion = "map"',
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {"funding_rate": {"source": "rate", "unknown": True}},
                }
            },
            "unknown mapping keys",
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {"funding_rate": {"constant": [1, 2]}},
                }
            },
            "constant must be",
        ),
        (
            {
                "normalization": {
                    "target": "custom",
                    "canonical_schema": "funding_rate@1",
                    "timestamp_encoding": "milliseconds",
                    "mapping": {"funding_rate": {"position": -1}},
                }
            },
            "non-negative integer",
        ),
    ],
)
def test_profile_structural_validation_rejects_invalid_definitions(
    overrides: dict[str, object], message: str
) -> None:
    with pytest.raises(FinThesisError, match=re.escape(message)):
        profiles.validate_profile_document(profile_document(**overrides))


def test_profile_structural_validation_accepts_minimal_definition() -> None:
    parsed = profiles.validate_profile_document(profile_document())
    assert parsed["schema_id"] == "funding_rate"
    assert parsed["mapping"] == {"event_timestamp_ns": {"source": "fundingTime"}}
