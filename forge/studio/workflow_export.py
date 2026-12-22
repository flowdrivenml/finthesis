"""Reproduce the exact saved recipe in a private, explicitly executed notebook."""

import hashlib
import json
import os
from contextlib import ExitStack
from textwrap import indent
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.application.actions import WORKFLOW_CONTROLS
from forge.historical.archives.storage.files import disk
from forge.lab import projects
from forge.lab.editors import Editor
from forge.shared.database.connection import selected_registry_id
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import operation_recipes as recipes
from forge.studio.workflow_library import Name, Saved, checked


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal[
        "validate",
        "plan",
        "map",
        "download",
        "prepare",
        "run",
        "resume",
        "register",
        "execute",
        "inspect",
    ]
    stop_after_prepare: bool = False
    verify_local: bool = False
    refresh: bool = False
    allow_partial: bool = False
    dry_run: bool = False
    limit: int | None = Field(default=None, ge=1, le=10000)
    rate: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    def validate_for(self, family: recipes.Family) -> None:
        action = self.action
        if self.stop_after_prepare and (family, action) != ("pipeline", "run"):
            raise HTTPException(422, "Stop after preparation applies only to a pipeline run.")
        if self.verify_local and (family, action) != ("acquisition", "plan"):
            raise HTTPException(422, "Local verification requires an acquisition plan.")
        if self.refresh and (family != "acquisition" or action not in ("map", "download")):
            raise HTTPException(422, "Refresh requires acquisition mapping or download.")
        if self.limit is not None and (family, action) != ("acquisition", "plan"):
            raise HTTPException(422, "Set a result limit when planning acquisition.")
        if self.rate is not None and (family != "acquisition" or action not in ("map", "download")):
            raise HTTPException(422, "Set requests per second when mapping or downloading.")
        if self.allow_partial and (family != "normalize" or action not in ("run", "execute")):
            raise HTTPException(
                422, "Partial registration applies only to normalization execution."
            )
        if self.dry_run and (
            family not in {"normalize", "merge", "convert"} or action != "prepare"
        ):
            raise HTTPException(422, "Preview applies only to preparation.")

    def calls(self, family: recipes.Family) -> dict[str, str]:
        self.validate_for(family)
        if self.action not in WORKFLOW_CONTROLS[recipes.FAMILIES[family][1]]:
            raise HTTPException(422, "Choose an action on a saved recipe.")
        plan: list[str] = []
        execution: list[str] = []
        if self.verify_local:
            plan.append("verify_local=True")
        if self.limit is not None:
            plan.append(f"limit={self.limit}")
        if self.stop_after_prepare:
            execution.append('stop_after="normalize.prepare"')
        if self.allow_partial:
            execution.append("allow_partial=True")
        if self.refresh:
            execution.append("refresh=True")
        if self.rate is not None:
            execution.append(f"requests_per_second={self.rate!r}")
        planning = "recipe.plan(" + ", ".join(plan) + ")"
        if self.action in {"run", "download"}:
            return {"plan": planning, "run": "recipe.run(" + ", ".join(execution) + ")"}
        method = {
            "validate": "recipe.validate()",
            "inspect": "recipe.inspect()",
            "map": "recipe.map(" + ", ".join(execution) + ")",
            "prepare": planning if self.dry_run else "recipe.prepare()",
            "plan": planning,
        }
        return {"plan": method[self.action], "run": ""}


class Export(Saved):
    options: Options
    mode: Literal["reference", "snapshot"] = "reference"


class WorkflowNotebook(Export):
    project: str = Field(pattern=r"^[a-f0-9-]{36}$")
    editor: Editor
    notebook: Name
    registry: str


def setup(
    context: ApplicationContext,
    body: Saved,
    registry: str,
    *,
    mode: Literal["reference", "snapshot"] = "reference",
) -> tuple[str, str]:
    from forge.workflows import recipe_python, saved_recipe_python

    raw = checked(context, body).submitted
    text = raw.decode()
    sha256 = hashlib.sha256(raw).hexdigest()
    recipes.validate_edit(body.family, text)
    if mode == "snapshot":
        code = recipe_python(
            body.family, text, testing=context.testing, registry_id=registry, name=body.name
        ).rstrip()
    else:
        code = saved_recipe_python(
            body.family,
            body.name,
            testing=context.testing,
            registry_id=registry,
            expected_sha256=sha256,
        ).rstrip()
    return code, sha256


def format_notebook_snippet(code: str, plan: str, run: str) -> str:
    """Return the exact inert notebook-ready Python preview."""
    lines = [code, "", "# Review before running in a notebook."]
    if run:
        lines.append(f"# plan = await {plan}")
        lines.append(f"# result = await {run}")
    else:
        lines.append(f"# result = await {plan}")
    return "\n".join(lines) + "\n"


def format_standalone_script(code: str, plan: str, run: str) -> str:
    """Return a standalone executable Python script using asyncio.run()."""
    body_lines = [code]
    if run:
        body_lines.extend(
            [
                "",
                f"plan = await {plan}",
                "print(plan)",
                "# Uncomment after reviewing the plan to execute:",
                f"# result = await {run}",
                "# print(result)",
            ]
        )
    else:
        body_lines.extend(["", f"result = await {plan}", "print(result)"])
    indented = indent("\n".join(body_lines), "    ")
    return (
        "import asyncio\n\n\n"
        "async def main() -> None:\n"
        f"{indented}\n\n\n"
        'if __name__ == "__main__":\n'
        "    asyncio.run(main())\n"
    )


def marimo(code: str, plan: str, run: str) -> str:
    action = plan.split("(")[0].split(".")[-1].capitalize()
    output = "plan" if run else "result"
    execution = (
        f"""
@app.cell
def _(mo, plan):
    mo.stop(
        plan.status not in ("planned", "ready", "prepared", "completed") or bool(plan.blockers),
        mo.md("Resolve the plan blockers before execution."),
    )
    execute = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label="Run reviewed workflow",
        kind="warn",
    )
    consumed = [0]
    execute
    return consumed, execute


@app.cell
async def _(consumed, execute, mo, recipe):
    # Consume the click before awaiting, even if execution fails.
    mo.stop(execute.value <= consumed[0])
    consumed[0] = execute.value
    result = await {run}
    result
    return (result,)

"""
        if run
        else ""
    )
    return f'''import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    mo.md("""
    # Reproduce a historical workflow

    Review the recipe and registry first. Planning may contact providers.
    Execution can download archives, run the Engine and write registry records.
    Open existing publications with MarketData to analyze them without rerunning.
    """)
    return


@app.cell
def _():
{indent(code, "    ")}
    return ft, recipe


@app.cell
def _(mo, recipe):
    review = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label="{action} " + recipe.name,
    )
    reviewed = [0]
    review
    return review, reviewed


@app.cell
async def _(mo, recipe, review, reviewed):
    mo.stop(review.value <= reviewed[0])
    reviewed[0] = review.value
    {output} = await {plan}
    {output}
    return ({output},)

{execution}
if __name__ == "__main__":
    app.run()
'''


def jupyter(code: str, plan: str, run: str) -> str:
    cells: list[dict[str, object]] = [
        {
            "id": "review",
            "cell_type": "markdown",
            "metadata": {},
            "source": "# Reproduce a historical workflow\n\nReview the recipe and selected action before running cells. Planning can contact providers and retain evidence. Execution may download archives and write files and registry records.",
        }
    ]
    controls = [("recipe", code)]
    if run:
        controls.append(("plan", f"plan = await {plan}\nplan"))
        controls.append(
            ("execute", f"# Uncomment after reviewing the plan.\n# result = await {run}\n# result")
        )
    else:
        controls.append(("action", f"result = await {plan}\nresult"))
    for key, source in controls:
        cells.append(
            {
                "id": key,
                "cell_type": "code",
                "metadata": {},
                "source": source,
                "outputs": [],
                "execution_count": None,
            }
        )
    return (
        json.dumps(
            {
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
                "cells": cells,
            },
            indent=2,
        )
        + "\n"
    )


def publish(context: ApplicationContext, body: WorkflowNotebook) -> dict[str, str]:
    with WorkspaceOwnership(context.paths), ExitStack() as stack:
        project = projects.resolve(context.paths, body.project)
        if project.id != body.project:
            raise HTTPException(409, "Choose the current project again.")
        projects.validate_name(body.notebook)
        code, _ = setup(context, body, body.registry, mode=body.mode)
        renderer = marimo if body.editor == "marimo" else jupyter
        content = renderer(code, **body.options.calls(body.family))
        filename = body.notebook + (".py" if body.editor == "marimo" else ".ipynb")
        fd = projects.checked_directory(stack, project)
        try:
            os.mkdir("notebooks", dir_fd=fd)
        except FileExistsError:
            pass
        folder = os.open("notebooks", os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd)
        stack.callback(os.close, folder)
        try:
            projects.publish_exclusive(folder, filename, content)
        except FileExistsError as error:
            raise HTTPException(409, "Choose a new notebook name.") from error
        return {"notebook": "notebooks/" + filename}


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter(prefix="/recipe-library")

    @routes.post("/python")
    async def python(body: Export) -> dict[str, str]:
        registry = await selected_registry_id(context.paths.root)
        code, sha256 = await disk(setup, context, body, registry, mode=body.mode)
        calls = body.options.calls(body.family)
        return {
            "code": code,
            "snippet": format_notebook_snippet(code, **calls),
            "script": format_standalone_script(code, **calls),
            "registry": registry,
            "sha256": sha256,
            "mode": body.mode,
            **calls,
        }

    @routes.post("/notebook")
    async def notebook(body: WorkflowNotebook) -> dict[str, str]:
        if body.registry != await selected_registry_id(context.paths.root):
            raise HTTPException(409, "Registry changed. Review the workflow again.")
        return await disk(publish, context, body)

    return routes
