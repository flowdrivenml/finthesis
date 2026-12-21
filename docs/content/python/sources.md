# Discover and acquire data

Start with `ft = Workflows.open()` from [Python workflows](index.md). Archive capabilities describe supported requests. Catalogue rows describe instruments already observed in your chosen registry.

## Read the local catalogue

```python
print(await ft.exchanges())
print(await ft.markets(exchange="bybit"))
print(await ft.instruments(exchange="bybit", market="linear", search="BTCUSDT"))
print(await ft.readiness())
```

An empty result can mean a scope has never been collected. To request just Bybit linear metadata, explicitly run `await ft.sync(exchange="bybit", market="linear")`. This reuses current certified observations. For a full catalogue and ranking update use `ft init`. Local dataset inspection works offline.

## Download one instrument

Construct an acquisition and inspect cached availability. The end of the interval is exclusive. The request covers October 27 UTC.

```python
source = ft.acquisition(
    exchange="bybit", market="linear",
    instruments=["BTCUSDT"], streams=["trades"],
    start="2026-10-27", end="2026-10-28",
)
cached = await source.plan(verify_local=True)
print(cached.report.get("sampled_archives"))
```

Mapping contacts the provider and records discovery evidence. Downloading also verifies and registers the local bytes. Run these steps only when you want the data.

```python
mapping = await source.map()
mapping.require_success()
raw = (await source.run()).require_success()
print(raw.archive_ids)
```

Keep the archives for later or [normalize the selected revisions](processing.md). A rerun checks reuse. Exchange availability depends on the [archive route](../reference/acquisition-sources.md) and date.

## Import external recordings

Use the [synthetic trade file](../examples/catalogue/synthetic-trades.csv) from the checkout. In a managed project, set `root` to the directory containing the downloaded file. A declaration gives the recording its instrument identity. Register the corresponding [exchange, instrument and specifications](../examples/catalogue/index.md) before processing.

```python
from forge.workflows import ImportConfig, ImportIdentity

root = ft.project_root / "docs/content/examples/catalogue"
recording = ft.recipe(ImportConfig(
    source_key="sample", root=str(root),
    files=["synthetic-trades.csv"], data_type="trades",
    identity=ImportIdentity(
        exchange="example_exchange", market_category="equity",
        instrument_type="equity", symbol="AAPL",
    ),
))
sample = await recording.inspect()
print(sample.report["total_inputs"])
await recording.validate()
review = await recording.plan()
```

After reviewing the paths and catalogue identity, run `imported = (await recording.run()).require_success()`. Import creates a managed raw copy. For a declaration with an explicit format profile and historical specifications use `ft.load("registration", name)`, inspect and validate it, then plan and run. Registration planning retains frozen evidence. A changed input requires a new review. See [external data](../workflows/acquisition/external-data.md).
