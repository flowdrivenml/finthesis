import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo

    from forge.workflows import Workflows

    ft = Workflows.open()
    return ft, mo


@app.cell
def _(ft, mo):
    mo.md(
        f"""
        **FinThesis Research · 01 / 10 · {"Testing" if ft.testing else "Production"}**

        # Read a historical trade

        Inspect two synthetic ETHUSDT trades with integer nanosecond timestamps and exact decimal prices. The temporary Parquet files use the normalized layout. The provider request below is separate.
        """
    )


@app.cell
def _(mo):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from forge.datasets import MarketData
    from forge.datasets.fixtures import build

    with TemporaryDirectory() as _directory:
        _root = Path(_directory)
        build(_root)
        _dataset = MarketData(data_root=_root).open(_root / "datasets/normalized/101")
        _trades = _dataset.trades(symbol="ETHUSDT")
        _batch = next(_trades.batches(columns=["price", "quantity_base"], batch_size=2))
        prices = _batch.column("price").to_pylist()
        sample = (
            _trades.scan(columns=["event_timestamp_ns", "symbol"]).limit(2).collect()
        )
    mo.vstack(
        [
            mo.md(
                "### Polars and Arrow\nProject timestamps and symbols in Polars. Read the original decimal values through Arrow to retain their scale."
            ),
            sample,
            mo.plain_text(str(prices)),
        ]
    )
    return prices, sample


@app.cell
async def _(ft, mo):
    request = ft.acquisition(
        exchange="binance",
        market="linear",
        instruments=["ETHUSDT"],
        streams=["trades"],
        start="2026-10-27",
        end="2026-10-28",
    )
    preflight = await request.plan()
    mo.vstack(
        [
            mo.md(
                "## Check one UTC day\nThe plan reads cached archive metadata. An empty cache leaves availability unresolved."
            ),
            mo.accordion({"Acquisition recipe": mo.plain_text(request.to_toml())}),
            mo.json(preflight.report),
        ]
    )
    return preflight, request


@app.cell
def _(mo, preflight):
    preflight.require_success()
    mo.output.append(
        mo.md(
            "**Network and storage** · This action can contact Binance and save raw archives in the selected workspace."
        )
    )
    run = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label="Download or reuse one day of Binance trades",
        kind="warn",
    )
    consumed = [0]
    mo.vstack([run])
    return consumed, run


@app.cell
async def _(consumed, mo, request, run):
    # Consume each click before the first await, including failed attempts.
    mo.stop(run.value <= consumed[0])
    consumed[0] = run.value
    raw = await request.run()
    mo.md(
        f"**{raw.status}** · Run `{raw.run_id}` · Local archive IDs `{raw.archive_ids}`"
    )
    return (raw,)


if __name__ == "__main__":
    app.run()
