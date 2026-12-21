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
        **FinThesis Research · 08 / 10 · {"Testing" if ft.testing else "Production"}**

        # Run the Bybit pipeline

        Start with the included Bybit quick start. Its three UTC days cover October 27–29, 2026. FinThesis requests BTCUSDT linear perpetual trades and Level 2 order book updates, normalizes them and merges the resulting files.
        """
    )


@app.cell
def _(ft, mo):
    name = "bybit_quickstart"
    mo.stop(
        name not in ft.recipes("pipeline"),
        mo.md("Install the included Bybit recipe in the selected workspace."),
    )
    pipeline = ft.load("pipeline", name)
    mo.plain_text(pipeline.to_toml())
    return (pipeline,)


@app.cell
async def _(mo, pipeline):
    plan = await pipeline.plan()
    mo.vstack(
        [
            mo.md(f"## Local plan · {plan.status}"),
            mo.json(plan.report["stages"]),
            mo.accordion(
                {
                    "Blockers and runtime checks": mo.json(
                        {
                            "blockers": list(plan.blockers),
                            "runtime": plan.report["runtime_availability"],
                        }
                    )
                }
            ),
            mo.md(
                "**Network, storage and computation** · Execution can download large archives, run the Rust Engine and register publications. Check the historical specifications and available disk space first."
            ),
        ]
    )
    return (plan,)


@app.cell
def _(mo, plan):
    mo.stop(
        plan.status != "planned", mo.md("Resolve the plan blockers before execution.")
    )
    run = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label="Run the three-day pipeline",
        kind="warn",
    )
    consumed = [0]
    mo.vstack([run])
    return consumed, run


@app.cell
async def _(consumed, mo, pipeline, run):
    # Consume each click before the first await, including failed attempts.
    mo.stop(run.value <= consumed[0])
    consumed[0] = run.value
    from collections import deque

    recent = deque(maxlen=32)
    result = await pipeline.run(progress=recent.append)
    mo.vstack(
        [
            mo.md(f"**{result.status}** · Run {result.run_id}"),
            mo.ui.table(
                [{"Stage": _e.stage or "Pipeline", "State": _e.state} for _e in recent],
                selection=None,
            ),
        ]
    )
    return (result,)


@app.cell
async def _(ft, mo, result):
    mo.stop(
        result.status != "completed",
        mo.md("Inspect the run in notebook 09 before retrying."),
    )
    dataset = await ft.open_dataset(result)
    trades = dataset.trades(symbol="BTCUSDT")
    trades.head(12, input_rows=4096, columns=["event_timestamp_ns", "symbol", "trade"])
    return dataset, trades


if __name__ == "__main__":
    app.run()
