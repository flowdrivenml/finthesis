"""Describe the standard file to Normalize as an ordinary profile.

The layout sits beside any built-in definition of the same market under an
`.import-<hex>` ID, so exchange downloads keep their own interpretation.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from forge.shared.config.toml import dumps

_DECIMAL = {"type": "decimal"}
_NANOSECONDS = {"type": "integer", "encoding": "unix_nanoseconds"}


def _trades(quantity: str, with_id: bool, with_receive: bool) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "time": _NANOSECONDS,
        "price": _DECIMAL,
        "size": _DECIMAL,
        "side": {"type": "string"},
    }
    normalization: dict[str, Any] = {
        "target": "trade",
        "quantity_encoding": quantity,
        "event_timestamp": {"field": "time"},
        "quantity": {"field": "size"},
        "price": {"field": "price"},
        "side": {
            "transform": "map",
            "field": "side",
            "values": {"buy": "buy", "sell": "sell", "unknown": "unknown"},
        },
    }
    source: dict[str, Any] = {
        "container": "gzip",
        "format": "csv",
        "record_format": "rows",
        "header": True,
        "ordering": "chronological",
        "granularity": "daily",
    }
    if with_id:
        # Never deduplicated: nothing says these IDs are unique for the venue.
        source["trade_id_scope"] = "source_local"
        fields["trade_id"] = {"type": "string"}
        normalization["trade_id"] = {"field": "trade_id"}
    if with_receive:
        fields["receive_time"] = _NANOSECONDS
        normalization["system_timestamp"] = {"field": "receive_time"}
    return {"source": source, "fields": fields, "normalization": normalization}


def _depth(quantity: str, with_receive: bool) -> dict[str, Any]:
    levels = {"type": "array", "level_format": ["price", "quantity"]}
    fields: dict[str, Any] = {
        "t": _NANOSECONDS,
        "k": {"type": "string", "values": ["snapshot", "update"]},
        "u": {"type": "integer"},
        "b": levels,
        "a": levels,
    }
    normalization: dict[str, Any] = {
        "quantity_encoding": quantity,
        "asks": {"field": "a"},
        "bids": {"field": "b"},
        "event_timestamp": {"field": "t"},
        "rules": [
            {
                "target": "l2_snapshot",
                "snapshot": {"type": "single_event"},
                "event_filter": {"field": "k", "equals": "snapshot"},
            },
            {
                "target": "l2_update",
                "event_filter": {"field": "k", "equals": "update"},
                "update_semantics": {
                    "type": "absolute_level",
                    "zero_quantity": "delete",
                    "nonzero_quantity": "set",
                },
            },
        ],
    }
    if with_receive:
        fields["r"] = _NANOSECONDS
        normalization["system_timestamp"] = {"field": "r"}
    return {
        "source": {
            "container": "gzip",
            "format": "jsonl",
            "record_format": "events",
            "ordering": "chronological",
            "granularity": "daily",
        },
        "fields": fields,
        "normalization": normalization,
    }


def build(
    *,
    exchange: str,
    instrument_type: str,
    market_category: str,
    kind: str,
    quantity: str,
    with_id: bool,
    with_receive: bool,
) -> tuple[str, str]:
    """Return the profile ID and its TOML. The same layout gives the same ID."""
    body = (
        _trades(quantity, with_id, with_receive)
        if kind == "trades"
        else _depth(quantity, with_receive)
    )
    identity = f"{exchange}.{instrument_type}.{market_category}.{kind}"
    digest = hashlib.sha256(json.dumps([identity, body], sort_keys=True).encode()).hexdigest()[:12]
    profile_id = f"{identity}.import-{digest}"
    prefix = "GATE" if exchange == "gateio" else exchange.upper().replace("_", "-")
    header = {
        "schema_version": 2,
        "kind": "profile",
        "id": profile_id,
        # Unique per layout; built-in codes are small numbers.
        "format_code": f"{prefix}-{'T' if kind == 'trades' else 'B'}{int(digest, 16) + 1000}",
        "exchange": exchange,
        "instrument_type": instrument_type,
        "market_category": market_category,
    }
    return profile_id, dumps({**header, **body})
