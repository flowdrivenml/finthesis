"""What a dataset of My data was asked for, read back from its name and market."""

from __future__ import annotations

from typing import cast, get_args

from pydantic import ValidationError

from forge.datastore.store import Dataset
from forge.getdata.jobs import GetKind
from forge.getdata.targets import MORE_NAMES, DataTarget, SourceTarget

_KINDS = cast("tuple[str, ...]", get_args(GetKind.__value__))


def target_of(dataset: Dataset) -> tuple[DataTarget, GetKind, str] | None:
    """What Get data was asked for when it made this dataset."""
    parts = dataset.name.split("/")
    if dataset.kind != "raw" or len(parts) != 4 or not dataset.markets:
        return None
    data = parts[3]
    family = data.split("-")[0]
    kind = "mark-index" if family in ("mark", "index") else "bars" if family == "bars" else data
    if kind not in _KINDS:
        return None
    market = dataset.markets[0]
    try:
        target = DataTarget.model_validate(
            {
                "source": dataset.source,
                "type": market.instrument,
                "category": parts[1].removesuffix("-futures"),
                "symbol": market.symbol,
                "base": market.base,
                "quote": market.quote,
                "settle": market.settle,
                "price_step": market.tick_size,
                "size_step": market.size_step,
                "contract_size": market.contract_size,
            }
        )
        if target.dataset(data) != dataset.name:
            return None
    except (ValidationError, ValueError):
        return None
    return target, cast(GetKind, kind), data


def reads_as(dataset: Dataset) -> tuple[DataTarget | SourceTarget, str] | None:
    """What a notebook needs to know to read this original, wherever it came from."""
    if asked := target_of(dataset):
        return asked[0], asked[2]
    if dataset.kind != "raw" or dataset.source not in MORE_NAMES or not dataset.markets:
        return None
    market = dataset.markets[0]
    data = dataset.name.rsplit("/", 1)[-1]
    parts = (market.id or "").split(":")
    try:
        target = SourceTarget.model_validate(
            {
                "source": dataset.source,
                "venue": parts[1] if len(parts) > 2 else "",
                "type": market.instrument,
                "symbol": market.symbol,
                "base": market.base,
                "quote": market.quote,
                "number": (market.model_extra or {}).get("source_number"),
                "price_step": market.tick_size,
                "size_step": market.size_step,
            }
        )
    except (ValidationError, ValueError):
        return None
    return (target, data) if target.dataset(data) == dataset.name else None
