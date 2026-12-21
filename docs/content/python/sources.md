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

Start with your own recording. This example uses a local file of Bybit BTCUSDT linear perpetual trades. In a script or Jupyter notebook, enter its path when prompted. For marimo, use the [external import notebook](notebooks.md) and review the instrument declaration before importing.

Supply the actual venue, market and instrument. Use a distinct source key for each recording source. Check the [catalogue](../workflows/catalogue/index.md) and applicable historical specifications in your selected registry before processing.

```python
from pathlib import Path
from forge.workflows import ImportConfig, ImportIdentity

file = Path(input("Local trades file: ").strip()).expanduser().absolute()
if not file.is_file():
    raise ValueError("Select an existing trade recording.")
recording = ft.recipe(ImportConfig(
    source_key="bybit-linear-recorder", root=str(file.parent),
    files=[file.name], data_type="trades",
    identity=ImportIdentity(
        exchange="bybit", market_category="linear",
        instrument_type="perpetual", symbol="BTCUSDT",
    ),
))
sample = (await recording.inspect()).require_success()
print(sample.report["total_inputs"])
(await recording.validate()).require_success()
review = (await recording.plan()).require_success()
print(review.status)
```

After reviewing the paths and catalogue identity, run `imported = (await recording.run()).require_success()`. Import creates a managed raw copy. For a declaration with an explicit format profile and historical specifications use `ft.load("registration", name)`, inspect and validate it, then plan and run. Registration planning retains frozen evidence. A changed input requires a new review. See [external data](../workflows/acquisition/external-data.md).
