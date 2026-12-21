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
        **FinThesis Research · 03 / 10 · {"Testing" if ft.testing else "Production"}**

        # Trace streams across venues

        Combine Bybit and Binance spot trades in one chronological pipeline. The half-open interval covers October 27 UTC. A venue and a native symbol together identify which BTCUSDT market contributed each event.
        """
    )


@app.cell
def _(ft):
    selections = (
        ft.pipeline()
        .acquire(
            exchange="bybit",
            market="spot",
            instruments=["BTCUSDT"],
            streams=["trades"],
            start="2026-10-27",
            end="2026-10-28",
        )
        .include(
            exchange="binance",
            market="spot",
            instruments=["BTCUSDT"],
            streams=["trades"],
        )
    )
    across = selections.normalize().merge(timeline_ordering="chronological")
    return (across,)


@app.cell
async def _(across, mo):
    plan = await across.plan()
    mo.vstack(
        [
            mo.md(f"**Local plan · {plan.status}**"),
            mo.plain_text(across.to_toml()),
            mo.accordion(
                {"Runtime checks": mo.json(plan.report["runtime_availability"])}
            ),
        ]
    )
    return (plan,)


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
    events = timeline.head(
        3,
        columns=[
            "event_timestamp_ns",
            "exchange",
            "symbol",
            "stream_id",
            "stream_rank",
        ],
        input_rows=4096,
    )
    mo.vstack(
        [
            mo.md(
                "## Read event provenance\nCompare the stream identifiers across consecutive events in your selected merge. The publication can come from a different recipe."
            ),
            events,
        ]
    )
    return (events,)


if __name__ == "__main__":
    app.run()
