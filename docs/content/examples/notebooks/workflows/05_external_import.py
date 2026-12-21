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
        **FinThesis Research · 05 / 10 · {"Testing" if ft.testing else "Production"}**

        # Import an external recording

        Supply an AAPL trade recording from October 28, 2024 UTC. Edit the venue, date and specification below to match your own evidence. Declare the local source and historical price increment before copying the file into managed storage.
        """
    )


@app.cell
def _(mo):
    source_path = mo.ui.text(label="Local CSV path", full_width=True).form()
    mo.vstack([source_path])
    return (source_path,)


@app.cell
def _(source_path, mo):
    from pathlib import Path

    mo.stop(
        not source_path.value,
        mo.md("Choose a local trade CSV to inspect before import."),
    )
    recording = Path(source_path.value).expanduser().resolve()
    mo.stop(not recording.is_file(), mo.md("Check your recording path."))
    return (recording,)


@app.cell
def _(ft, recording):
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal
    from forge.workflows import (
        AcquisitionInterval,
        HistoricalSpecs,
        ImportConfig,
        ImportIdentity,
    )

    day = datetime(2024, 10, 28, tzinfo=UTC)
    end = day + timedelta(days=1)
    import_recipe = ft.recipe(
        ImportConfig(
            source_key="research-example-equity",
            root=str(recording.parent),
            files=[recording.name],
            data_type="trades",
            identity=ImportIdentity(
                exchange="example_exchange",
                market_category="equity",
                instrument_type="equity",
                symbol="AAPL",
            ),
            interval=AcquisitionInterval(start=day, end=end),
            specifications=HistoricalSpecs(
                base_asset="AAPL",
                quote_asset="USD",
                quantity_type="base",
                tick_size=Decimal("0.01"),
                valid_from=day,
                valid_to=end,
                provenance="Researcher declaration for local AAPL recording",
            ),
        )
    )
    return (import_recipe,)


@app.cell
async def _(import_recipe, mo):
    source = await import_recipe.inspect()
    plan = await import_recipe.plan()
    mo.vstack(
        [
            mo.md(
                "## Review the source\nThe first column is a UTC timestamp in nanoseconds. The other fields are price, base quantity and side."
            ),
            mo.json(source.report["inputs"]),
            mo.accordion(
                {"Import configuration": mo.plain_text(import_recipe.to_toml())}
            ),
            mo.md(
                "**Write to this workspace** · Import creates a managed raw copy and registry evidence. Normalization also needs a compatible profile and a registered instrument."
            ),
        ]
    )
    return (plan,)


@app.cell
def _(mo, plan):
    plan.require_success()
    run = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label="Import the reviewed CSV",
        kind="warn",
    )
    consumed = [0]
    mo.vstack([run])
    return consumed, run


@app.cell
async def _(consumed, import_recipe, mo, run):
    # Consume each click before the first await, including failed attempts.
    mo.stop(run.value <= consumed[0])
    consumed[0] = run.value
    imported = await import_recipe.run()
    mo.vstack(
        [
            mo.md(f"**{imported.status}** · Run {imported.run_id}"),
            mo.json(imported.report["counts"]),
        ]
    )
    return (imported,)


if __name__ == "__main__":
    app.run()
