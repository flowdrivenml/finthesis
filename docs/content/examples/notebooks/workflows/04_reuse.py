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
        **FinThesis Research · 04 / 10 · {"Testing" if ft.testing else "Production"}**

        # Reopen a registered publication

        Inspect a completed historical merge without submitting a processing job. Choose an entry from the first twenty results. A retained identifier can outlive its physical files.
        """
    )


@app.cell
async def _(ft, mo):
    page = await ft.datasets.find(operation="merge", limit=20)
    options = [str(_row["publication_id"]) for _row in page["publications"]]
    mo.stop(
        not options,
        mo.md(
            "No merged publications here yet. Try the synthetic data in notebook 01 or run notebook 08."
        ),
    )
    publication = mo.ui.dropdown(
        options, searchable=True, label="Registry publication ID"
    )
    mo.vstack([publication])
    return (publication,)


@app.cell
async def _(ft, mo, publication):
    mo.stop(not publication.value)
    existing = await ft.datasets.open(publication_id=int(publication.value))
    streams = existing.streams()
    streams.select(
        "exchange",
        "symbol",
        "stream_id",
        "kind",
        "observed_start_ns",
        "observed_end_ns",
    )
    return existing, streams


@app.cell
def _(mo, streams):
    stream = mo.ui.dropdown(
        streams["stream_id"].to_list(), label="Logical stream", searchable=True
    )
    mo.vstack(
        [
            mo.md(
                "## Bounded preview\nRead up to ten matches from the first 4,096 input rows. A sparse stream may have no matches in this sample."
            ),
            stream,
        ]
    )
    return (stream,)


@app.cell
def _(existing, mo, stream):
    mo.stop(not stream.value)
    selected = existing.select(stream_id=stream.value)
    preview = selected.head(
        10, input_rows=4096, columns=["event_timestamp_ns", "symbol", "stream_id"]
    )
    mo.vstack([preview])
    return (preview,)


if __name__ == "__main__":
    app.run()
