"""Curated marimo source. The gallery and the generated file share the same cell definitions."""

from collections.abc import Iterator
from pprint import pformat
from string import Template

from forge.shared.templates import Dependencies, Descriptor, Identity, Scalar

PRIMARY_TEMPLATES = ("blank", "exploration", "optimize")

_OBJECTIVES = {
    "blank": (
        "Blank notebook",
        "Start a clean notebook connected to your workspace.",
    ),
    "exploration": (
        "Explore dataset",
        "Open one of your datasets lazily with Polars and look at its first rows.",
    ),
    "optimize": (
        "Optimize and track",
        "Run an Optuna parameter study and log trials to local MLflow.",
    ),
    "studies": (
        "Study comparison",
        "Compare completed trials within one inactive study and a single objective.",
    ),
}

_HEADER = '''import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    mo.md("""
    # $title

    $objective
    """)
    return


@app.cell
def _():
    provenance = $provenance
    return (provenance,)


$inputs

@app.cell
def _(mo, provenance):
    mo.accordion({"Research configuration": mo.json(provenance)})
    return
'''


UNBOUND = """@app.cell
def _():
    from forge.lab.research import Research

    research_project = Research.open($project)
    research_inputs = ()
    return research_inputs, research_project
"""


_STUDIES = """
@app.cell
def _(mo, research_project):
    from forge.lab.optimization import baselines

    _page = baselines.discover(research_project, limit=25)
    studies = {
        _s["study_id"]: _s for _s in _page["studies"]
        if _s["backend"] and _s["trial_ceiling"] is not None
    }
    mo.stop(not studies, mo.md("No readable inactive study storage in the first 25 declarations."))
    study = mo.ui.dropdown(list(studies), label="Study UUID")
    mo.hstack([study])
    return studies, study


@app.cell
def _(mo, research_project, studies, study):
    from uuid import UUID

    from forge.lab.optimization.sessions import history

    mo.stop(not study.value, mo.md("Select a study to read the first 100 trials."))
    _declaration = studies[study.value]
    trials = history(
        research_project, UUID(study.value), digest=_declaration["digest"], limit=100
    )["trials"]
    objective = mo.ui.dropdown(_declaration["objectives"], label="Objective")
    mo.vstack([mo.md(f"Definition digest: {_declaration['digest']}"), objective])
    return objective, trials


@app.cell
def _(mo, objective, studies, study, trials):
    import altair as alt
    import polars as pl

    mo.stop(not objective.value, mo.md("Select an objective."))
    _index = studies[study.value]["objectives"].index(objective.value)
    _values = [
        {"trial": _trial["number"], "value": _trial["values"][_index]}
        for _trial in trials if _trial["state"] == "COMPLETE" and _trial["values"]
    ]
    mo.stop(not _values, mo.md("No completed trials in this page."))
    _chart = alt.Chart(pl.DataFrame(_values)).mark_point().encode(
        x="trial:Q", y="value:Q", tooltip=["trial:Q", "value:Q"]
    )
    mo.vstack([mo.ui.altair_chart(_chart.properties(width="container")), mo.ui.table(_values)])
    return
"""


_BLANK = """import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


$inputs


@app.cell
def _():
    import marimo as mo

    return (mo,)


if __name__ == "__main__":
    app.run()
"""


_EXPLORE = """import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo

    from forge.datastore import data
    from forge.datastore.store import Store
    return Store, data, mo


$inputs

@app.cell
def _(Store, mo, research_project):
    _names = sorted(
        name for kind, name in Store(research_project.paths).names() if kind == "canonical"
    )
    mo.stop(not _names, mo.md("Nothing to explore yet. Use **Get data** or **My data** first."))
    name = mo.ui.dropdown(_names, value=_names[0], label="Dataset")
    name
    return (name,)


@app.cell
def _(data, name, research_project):
    trades = data(name.value, paths=research_project.paths)  # a Polars LazyFrame
    trades.head(25).collect()
    return (trades,)


@app.cell
def _():
    # Continue your analysis here.
    analysis_notes = ""
    return (analysis_notes,)


if __name__ == "__main__":
    app.run()
"""


_OPTIMIZE = """import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    return (mo,)


$inputs

@app.cell
def _(mo):
    run_btn = mo.ui.run_button(label="Run optimization")
    n_trials = mo.ui.number(start=1, stop=500, value=20, label="Trials")
    mo.hstack([n_trials, run_btn], align="center")
    return n_trials, run_btn


@app.cell
def _():
    # Define your objective: load data with data("name") and use the trial parameters.
    # Return a float score (or raise NotImplementedError until implemented).
    def objective(trial):
        raise NotImplementedError("Define your evaluation metric inside objective(trial).")
    return (objective,)


@app.cell
def _(mo, n_trials, objective, research_project, run_btn):
    mo.stop(
        not run_btn.value,
        mo.md("Configure your objective above, then click **Run optimization**."),
    )
    # Create or resume a managed Optuna study using forge.lab.optimization:
    #   from forge.lab.optimization import StudyDefinition
    #   from forge.lab.optimization.sessions import open_study
    #
    # When opened through Studio, MLFLOW_TRACKING_URI and MLFLOW_ARTIFACT_ROOT
    # are configured automatically; session.optimize(...) logs trials to MLflow.
    summary = {
        "project": research_project.project.name,
        "requested_trials": int(n_trials.value),
        "status": "Define a StudyDefinition and open_study(...) to execute.",
    }
    summary
    return (summary,)


if __name__ == "__main__":
    app.run()
"""


_FOOTER = '''
@app.cell
def _(mo):
    mo.md("""
    ## Observations

    Record the input scope, unexpected gaps and alternative explanations here.
    """)
    return


if __name__ == "__main__":
    app.run()
'''


def inventory() -> Iterator[tuple[Descriptor, bytes]]:
    sources = {
        "blank": (_BLANK, ["marimo"]),
        "exploration": (_EXPLORE, ["marimo", "polars"]),
        "optimize": (_OPTIMIZE, ["marimo", "optuna", "mlflow"]),
        "studies": (None, ["marimo", "polars", "altair"]),
    }
    for name, (title, objective) in _OBJECTIVES.items():
        cells, python = sources[name]
        descriptor = Descriptor(
            schema_version=1,
            template=Identity(
                name=name, version="1.0.0", category="research/notebooks", description=objective
            ),
            dependencies=Dependencies(python=python),
        )
        if cells is None:
            header = Template(_HEADER).safe_substitute(title=title, objective=objective)
            cells = header + _STUDIES + _FOOTER
        # The setup cell is part of the template fingerprint.
        yield descriptor, "\0".join((cells, UNBOUND)).encode()


def render(
    source: bytes,
    project: str,
    reference: str,
    fingerprint: str,
    parameters: dict[str, Scalar],
) -> str:
    cells, setup = source.decode().split("\0")
    provenance = dict(
        project=project, template=reference, fingerprint=fingerprint, parameters=parameters
    )
    metadata = pformat(provenance, width=84, sort_dicts=False).replace("\n", "\n    ")
    return Template(cells).safe_substitute(
        provenance=metadata, inputs=Template(setup).substitute(project=repr(project))
    )
