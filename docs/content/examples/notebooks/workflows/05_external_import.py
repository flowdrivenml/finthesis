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

        Inspect a one-row synthetic equity recording from the FinThesis examples. Declare the local source and historical price increment before copying the file into managed storage.
        """
    )


@app.cell
def _(ft, mo):
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from forge.workflows import (
        AcquisitionInterval,
        HistoricalSpecs,
        ImportConfig,
        ImportIdentity,
    )

    recording = ft.project_root / "docs/content/examples/catalogue"
    mo.stop(
        not (recording / "synthetic-trades.csv").is_file(),
        mo.md(
            "This example requires the catalogue fixtures from the FinThesis checkout."
        ),
    )
    day = datetime(2024, 10, 28, tzinfo=UTC)
    end = day + timedelta(days=1)
    import_recipe = ft.recipe(
        ImportConfig(
            source_key="research-example-equity",
            root=str(recording),
            files=["synthetic-trades.csv"],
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
                provenance="Synthetic catalogue example",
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
        label="Import the synthetic CSV",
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
