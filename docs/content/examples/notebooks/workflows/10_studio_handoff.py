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
        **FinThesis Research · 10 / 10 · {"Testing" if ft.testing else "Production"}**

        # Reproduce a Studio workflow

        In Studio, save a pipeline and choose View Python. This example creates the same editable source from the selected recipe in your active registry. For analysis of existing results, open a publication directly as in notebook 04.
        """
    )


@app.cell
def _(ft, mo):
    names = ft.recipes("pipeline")
    mo.stop(not names, mo.md("Save a pipeline in this workspace first."))
    chosen = mo.ui.dropdown(
        list(names), value=names[0], searchable=True, label="Managed pipeline"
    )
    mo.vstack([chosen])
    return (chosen,)


@app.cell
async def _(chosen, ft, mo):
    from forge.workflows import recipe_python

    saved = ft.load("pipeline", chosen.value)
    identity = await ft.registry_id()
    source = recipe_python(
        saved.family,
        saved.to_toml(),
        name=saved.name,
        registry_id=identity,
        testing=ft.testing,
    )
    mo.vstack(
        [
            mo.md(
                "## Reproduction code\nThe generated source pins the registry UUID and includes only the reviewed recipe. Inspect local paths before sharing it."
            ),
            mo.plain_text(source),
        ]
    )
    return (saved,)


@app.cell
async def _(ft, mo, saved):
    recipe = ft.parse(saved.family, saved.to_toml(), name=saved.name)
    plan = await recipe.plan()
    original = await saved.plan()
    assert plan.report["recipe"] == original.report["recipe"]
    assert plan.report["stages"] == original.report["stages"]
    mo.vstack(
        [
            mo.md(
                f"**{plan.status}** · Resolved recipes and stages match. Actual input availability can change before execution."
            ),
            mo.json(plan.report["stages"]),
            mo.md(
                "**Run only after review.** Execution may contact providers, write archives, launch the Engine and publish data."
            ),
        ]
    )
    return plan, recipe


@app.cell
def _(mo, plan):
    mo.stop(plan.status != "planned", mo.json(list(plan.blockers)))
    run = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label="Run reproduced pipeline",
        kind="warn",
    )
    consumed = [0]
    mo.vstack([run])
    return consumed, run


@app.cell
async def _(consumed, mo, recipe, run):
    # Consume each click before the first await, including failed attempts.
    mo.stop(run.value <= consumed[0])
    consumed[0] = run.value
    result = await recipe.run()
    mo.json(
        {
            "status": result.status,
            "run": result.run_id,
            "publications": list(result.publication_ids),
            "converted": list(result.output_refs),
        }
    )
    return (result,)


if __name__ == "__main__":
    app.run()
