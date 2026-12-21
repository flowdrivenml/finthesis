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
        **FinThesis Research · 07 / 10 · {"Testing" if ft.testing else "Production"}**

        # Review a quote conversion

        Choose an existing merged publication and a target quote. The Engine uses eligible trade references with a maximum age of 60 seconds. A price already expressed in the target currency needs no exchange rate.
        """
    )


@app.cell
async def _(ft, mo):
    sources = await ft.datasets.find(operation="merge", limit=20)
    _ids = [str(_row["publication_id"]) for _row in sources["publications"]]
    mo.stop(
        not _ids, mo.md("Run a merge first. Notebook 06 shows the preparation steps.")
    )
    selected = mo.ui.dropdown(_ids, label="Merged publication", searchable=True)
    quote = mo.ui.dropdown(["USDT", "USDC", "USD"], value="USDT", label="Target quote")
    mo.hstack([selected, quote], justify="start")
    return quote, selected


@app.cell
async def _(ft, mo, quote, selected):
    mo.stop(not selected.value or not quote.value)
    conversion = await ft.conversion(
        int(selected.value),
        target=quote.value,
        max_staleness_ns=60_000_000_000,
    )
    mo.vstack(
        [
            mo.md(
                "## Publication binding\nInspect the source interval, registry identity and manifest digest. Automatic selection can fail when no compatible reference route exists."
            ),
            mo.plain_text(conversion.to_toml()),
        ]
    )
    return (conversion,)


@app.cell
def _(mo, conversion):
    run = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label=f"Prepare, convert to {conversion.model.conversion.target_quote} and index",
        kind="warn",
    )
    consumed = [0]
    mo.vstack([run])
    return consumed, run


@app.cell
async def _(consumed, conversion, mo, run):
    # Consume each click before the first await, including failed attempts.
    mo.stop(run.value <= consumed[0])
    consumed[0] = run.value
    converted = await conversion.run()
    mo.vstack(
        [
            mo.md(f"**{converted.status}** · Run {converted.run_id}"),
            mo.json(
                {
                    "Indexed output references": list(converted.output_refs),
                    "Blockers": list(converted.blockers),
                }
            ),
        ]
    )
    return (converted,)


@app.cell
async def _(converted, ft, mo):
    mo.stop(len(converted.output_refs) != 1)
    dataset = await ft.datasets.open(output_ref=converted.output_refs[0])
    dataset.query(data_type="trades").head(8, input_rows=4096)
    return (dataset,)


if __name__ == "__main__":
    app.run()
