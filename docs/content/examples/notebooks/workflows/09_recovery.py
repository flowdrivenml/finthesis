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
        **FinThesis Research · 09 / 10 · {"Testing" if ft.testing else "Production"}**

        # Recover a stopped pipeline

        Review recent pipeline attempts before resuming the original run. The report records earlier outcomes. A retry still depends on today’s availability of the pinned inputs, runtime and registry.
        """
    )


@app.cell
async def _(ft, mo):
    history = await ft.runs.list(operation="pipeline", limit=20)
    mo.stop(
        not history,
        mo.md(
            "No pipeline runs in this registry. Run notebook 08 or inspect a testing workspace with retained runs."
        ),
    )
    run_id = mo.ui.dropdown(
        [_run.run_id for _run in history], label="Pipeline run", searchable=True
    )
    mo.vstack(
        [
            mo.ui.table(
                [
                    {"Run": _run.run_id, "Recipe": _run.recipe, "Status": _run.status}
                    for _run in history
                ],
                selection=None,
            ),
            run_id,
        ]
    )
    return history, run_id


@app.cell
async def _(ft, history, mo, run_id):
    mo.stop(not run_id.value)
    chosen = next(_row for _row in history if _row.run_id == run_id.value)
    report = await ft.runs.report(chosen.run_id)
    _stages = report.get("stages", {})
    mo.vstack(
        [
            mo.md(f"## Retained status · {chosen.status}"),
            mo.json({_name: _stage.get("state") for _name, _stage in _stages.items()}),
            mo.plain_text(
                str(report.get("error") or report.get("status") or "No recorded error.")
            ),
            mo.md(
                "Restoring missing input bytes or resolving registration failures may be necessary. Resume uses the retained recipe and can perform network and Engine work."
            ),
        ]
    )
    return chosen, report


@app.cell
def _(mo, chosen, report):
    mo.stop(
        chosen.status not in {"blocked", "failed", "interrupted", "stopped"}
        or not report.get("stages")
    )
    run = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label="Resume this pipeline",
        kind="warn",
    )
    consumed = [0]
    mo.vstack([run])
    return consumed, run


@app.cell
async def _(chosen, consumed, ft, mo, run):
    # Consume each click before the first await, including failed attempts.
    mo.stop(run.value <= consumed[0])
    consumed[0] = run.value
    from collections import deque

    events = deque(maxlen=50)
    resumed = await ft.resume(chosen.run_id, progress=events.append)
    mo.vstack(
        [
            mo.md(f"**{resumed.status}** · Run {resumed.run_id}"),
            mo.ui.table(
                [{"Stage": _e.stage or "Pipeline", "State": _e.state} for _e in events],
                selection=None,
            ),
        ]
    )
    return (resumed,)


if __name__ == "__main__":
    app.run()
