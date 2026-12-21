# Compose historical processing

Use [Workflows](index.md) with the registry that owns the input. An acquisition can stand alone. Normalization can retain separate files. Merge and quote conversion each require compatible inputs.

## Multiple instruments and exchanges

```python
inputs = ft.pipeline().acquire(
    exchange="bybit", market="linear",
    instruments=["BTCUSDT", "ETHUSDT"],
    streams=["trades", "order_book_l2"],
    start="2026-10-27", end="2026-10-30",
)
cross = inputs.include(
    exchange="binance", market="spot",
    instruments=["BTCUSDT"], streams=["trades"],
)
pipeline = cross.normalize().merge()
plan = await pipeline.plan()
print(plan.status, plan.blockers)
```

The five requests share one interval. The symbols retain their venue and market. Automatic ordering preserves causal dependencies in segmented depth. Merge orders events without making prices comparable across quotes. Review the [ordering rules](../concepts/ordering.md) and [time model](../concepts/time.mdx). To execute, use `await pipeline.run()`. To stop at raw archives, use `await cross.acquisition().run()` instead.

## Save or reload a recipe

```python
from pathlib import Path

text = pipeline.to_toml()
reviewed = ft.parse("pipeline", text)
print(reviewed.model.interval)
pipeline.export(Path("cross_market.toml"))
```

Export uses a new file. Use `ft.load("pipeline", "bybit_quickstart")` for a managed recipe and `ft.parse("pipeline", path.read_text())` for a standalone file. Reload and review a managed recipe after an edit.

## Normalize and merge independently

Use `raw` from [acquisition](sources.md#download-one-instrument) or pass a sequence of positive local archive IDs. The exact recipe pins the selected archive identities and profiles.

```python
normalized = (await ft.normalize(raw)).require_success()
print(normalized.publication_ids, normalized.file_ids)
```

`ft.normalize(raw)` resolves missing catalogue and historical evidence for
the selected remote archives before it binds the exact recipe. For a
read-only binding when evidence is already available, use
`normalization = await ft.normalization(raw)`. You can then review
`normalization.to_toml()` and run `await normalization.run()` explicitly.
Set `FINTHESIS_OFFLINE=1` before launching Python or Studio to restrict
acquisition and metadata collection to local evidence.

This leaves registered normalized files available for research. To merge the complete result, use `merged = (await ft.merge(normalized)).require_success()`. For a subset, inspect stream membership and choose primary files that belong to those publications.

```python
selection = await ft.merging(
    normalized.publication_ids, file_ids=normalized.file_ids,
)
await selection.validate()
merged = (await selection.run()).require_success()
```

Mixing unrelated file IDs or silently dropping a required stream would change the dataset. Check the [input rules](../workflows/merge.md) before preparing the merge.

## Convert a quote

The [converter](../workflows/conversion.md) requires Linux for atomic publication. For a merged USDT publication, keeping USDT exercises identity valuation. A different target requires an applicable reference route. The staleness bound below is 60 seconds.

```python
conversion = await ft.conversion(
    merged, target="USDT", max_staleness_ns=60_000_000_000,
)
converted = (await conversion.run()).require_success()
print(converted.output_refs)
```

For an external trade reference, pass `reference_publication_id` and `reference_stream_ids=[stream_id]` from the compatible registered merged reference publication. Check resolution in the prepared jobs. Converted outputs use indexed references. The input's publication ID continues to identify the original merge.
