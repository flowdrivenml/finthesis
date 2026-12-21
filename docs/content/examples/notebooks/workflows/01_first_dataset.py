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

        Select a registered merge and inspect trade timestamps and exact decimal prices. The provider request below is separate.
        """
    )


@app.cell
async def _(ft, mo):
    _page = await ft.datasets.find(operation="merge", limit=20)
    _options = [str(row["publication_id"]) for row in _page["publications"]]
    mo.stop(
        not _options,
        mo.md(
            "No merged publications yet. Prepare your first dataset with notebook 08."
        ),
    )
    publication = mo.ui.dropdown(
        _options, searchable=True, label="Choose a merged publication"
    )
    mo.vstack([publication])
    return (publication,)


@app.cell
async def _(ft, mo, publication):
    mo.stop(not publication.value)
    timeline = await ft.datasets.open(publication_id=int(publication.value))
    return (timeline,)


@app.cell
def _(timeline, mo):
    _trade_ids = [
        s.identity["stream_id"] for s in timeline.streams_by_key if s.kind == "trades"
    ]
    mo.stop(not _trade_ids, mo.md("Choose a publication containing trades."))
    trade = mo.ui.dropdown(_trade_ids, label="Trade stream")
    mo.vstack([trade])
    return (trade,)


@app.cell
def _(mo, timeline, trade):
    mo.stop(not trade.value)
    _trades = timeline.trades(stream_id=trade.value)
    sample = _trades.head(
        2, columns=["event_timestamp_ns", "symbol", "trade"], input_rows=4096
    )
    from decimal import Decimal as _Decimal

    prices = [_Decimal(row["price"]) for row in sample["trade"].to_list()]
    mo.vstack(
        [
            mo.md(
                "### Polars and Arrow\nFirst two trades in a bounded preview of 4,096 input rows. Keep decimal prices exact. A sparse stream may have no matches in the preview."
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
