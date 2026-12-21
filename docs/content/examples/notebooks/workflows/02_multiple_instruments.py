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
        **FinThesis Research · 02 / 10 · {"Testing" if ft.testing else "Production"}**

        # Plan a basket of instruments

        Review the archive requests for several Bybit linear perpetuals before committing bandwidth. This notebook reads the local cache only. Each selected pair produces its own request for each feed.
        """
    )


@app.cell
def _(mo):
    symbols = mo.ui.multiselect(
        options=["BTCUSDT", "ETHUSDT", "SOLUSDT"],
        value=["BTCUSDT", "ETHUSDT"],
        label="Instruments",
    )
    book = mo.ui.checkbox(label="Include Level 2 updates")
    mo.vstack([symbols, book])
    return book, symbols


@app.cell
def _(book, ft, mo, symbols):
    mo.stop(not symbols.value, mo.md("Select at least one instrument."))
    basket = ft.pipeline().acquire(
        exchange="bybit",
        market="linear",
        instruments=symbols.value,
        streams=["trades", "order_book_l2"] if book.value else ["trades"],
        start="2026-10-27",
        end="2026-10-28",
    )
    mo.ui.table(
        [
            {"Symbol": _r.scope.identifier, "Feed": _r.data_type}
            for _r in basket.requests
        ],
        selection=None,
    )
    return (basket,)


@app.cell
async def _(basket, mo):
    acquisition = basket.acquisition()
    local = await acquisition.plan(limit=10)
    mo.vstack(
        [
            mo.md(
                "## Download only\nThe cache sample covers at most ten archives. Run the recipe explicitly to acquire them."
            ),
            mo.plain_text(acquisition.to_toml()),
            mo.accordion({"Cached evidence": mo.json(local.report)}),
        ]
    )
    return acquisition, local


if __name__ == "__main__":
    app.run()
