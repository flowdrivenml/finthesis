"""Curated marimo source. The gallery and the generated file share the same cell definitions."""

from collections.abc import Iterator
from pprint import pformat
from string import Template

from forge.shared.templates import Dependencies, Descriptor, Identity, Parameter, Scalar

_OBJECTIVES = {
    "exploration": (
        "Historical exploration",
        "Which instruments and event types occur in this sample?",
    ),
    "trades": (
        "Trade flow",
        "Compare trade counts by reported side. Counts do not measure traded volume.",
    ),
    "depth": (
        "Order book depth",
        "Inspect changed levels by side. Updates do not reconstruct a full book.",
    ),
    "quality": (
        "Coverage and quality",
        "Compare observed clock availability. Bounds do not prove continuous coverage.",
    ),
    "distribution": ("Event distribution", "How are events distributed across UTC seconds?"),
    "multi-instrument": (
        "Instrument comparison",
        "Compare sampled counts by instrument. Select multiple streams for comparison.",
    ),
    "parameterized": (
        "Parameterized experiment",
        "How sensitive are counts to the time bucket width?",
    ),
    "studies": (
        "Study comparison",
        "Compare completed trials within one inactive study and a single objective.",
    ),
    "blank": (
        "Research notebook",
        "Describe the question, input assumptions and decision criteria.",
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

_BOUND = """@app.cell
async def _():
    from forge.lab.handoff import reopen as _reopen

    research_project, research_inputs = await _reopen(
$selection
    )
    return research_inputs, research_project
"""

_UNBOUND = """@app.cell
def _():
    from forge.lab.research import Research

    research_project = Research.open($project)
    research_inputs = ()
    return research_inputs, research_project
"""

_PREVIEW = """
@app.cell
def _():
    import altair as alt
    import polars as pl
    return alt, pl


@app.cell
def _(mo, pl, research_inputs):
    mo.stop(
        not research_inputs,
        mo.md("To bind data, choose **Use in Research** in Studio and select this template."),
    )
    # Sample up to eight file members. Reactive filters below only touch this in-memory frame.
    _members = [_rows for _group in research_inputs for _rows in _group]
    _records = []
    for _rows in _members[:8]:
        _kind = _rows.request.kind
        _clock = _rows.request.time_field
        _frame = _rows.head(128, input_rows=4096)
        for _row in _frame.iter_rows(named=True):
            _timestamp = _row[_clock]
            if _timestamp is None:
                continue
            _trade = _row.get("trade") or _row
            _depth = _row.get("depth") or _row
            _levels = _depth.get("changes", [_depth])
            _records.append({
                "instrument": str(_row["instrument_id"]),
                "stream": _rows.request.stream_id,
                "kind": _kind,
                "clock": _clock,
                "timestamp": _timestamp,
                "system_clock": "Missing" if _row.get("system_timestamp_ns") is None else "Present",
                "side": _trade.get("side") if _kind == "trades" else None,
                "price": str(_trade.get("price")) if _kind == "trades" else None,
                "levels": (
                    [_level["side"] for _level in _levels if _level.get("side") is not None]
                    if _kind == "depth" else []
                ),
            })
    mo.stop(
        not _records,
        mo.md("No timestamped rows in the bounded sample. This does not establish a gap."),
    )
    sample = pl.DataFrame(_records, infer_schema_length=None)
    mo.md(
        f"**Sampled rows · {sample.height}** · "
        f"Members sampled · {min(len(_members), 8)} of {len(_members)}. "
        "Up to 128 matches from the first 4,096 input rows per sampled member. "
        "All filters below apply to this sample only."
    )
    return (sample,)


@app.cell
def _(mo, sample):
    _instruments = sorted(sample["instrument"].unique().to_list())
    instrument = mo.ui.dropdown(["All", *_instruments], value="All", label="Instrument ID")
    event = mo.ui.dropdown(["All", "trades", "depth"], value="$kind", label="Event")
    start = mo.ui.text(value=str(sample["timestamp"].min()), label="Inclusive start (ns)")
    end = mo.ui.text(value=str(sample["timestamp"].max() + 1), label="Exclusive end (ns)")
    mo.vstack([mo.hstack([instrument, event]), mo.hstack([start, end])])
    return end, event, instrument, start


@app.cell
def _(end, event, instrument, mo, pl, sample, start):
    _bounds = [start.value.strip(), end.value.strip()]
    mo.stop(
        not all(0 < len(_t) <= 21 and _t.removeprefix("-").isdecimal() for _t in _bounds),
        mo.md("Enter integer nanosecond bounds."),
    )
    _lo, _hi = map(int, _bounds)
    mo.stop(not -(2**63) <= _lo < _hi <= 2**63, mo.md("Check interval bounds."))
    _query = sample.lazy().filter(pl.col("timestamp").is_between(_lo, _hi, closed="left"))
    if instrument.value != "All":
        _query = _query.filter(pl.col("instrument") == instrument.value)
    if event.value != "All":
        _query = _query.filter(pl.col("kind") == event.value)
    filtered = _query.collect()
    mo.stop(filtered.is_empty(), mo.md("No matches in this sample. Review the event or interval."))
    mo.ui.table(filtered.with_columns(pl.col("timestamp").cast(pl.String)), page_size=8)
    return (filtered,)
"""

_BUCKET = """
@app.cell
def _(mo, provenance):
    seconds = mo.ui.slider(1, 60, value=provenance["parameters"]["seconds"], label="Bucket (s)")
    mo.hstack([seconds])
    return (seconds,)
"""

_AGGREGATE = """
@app.cell
def _(filtered, mo, pl$extra):
    _values = $values
    counts = _values.drop_nulls().group_by("group").len().sort("group")
    mo.stop(counts.is_empty(), mo.md("Select compatible events for this analysis."))
    mo.md(f"**Observations · {counts['len'].sum()}** · Groups · {counts.height}")
    return (counts,)


@app.cell
def _(alt, counts, mo):
    _labels = alt.Axis(labelAngle=0 if counts.height <= 4 else -45, labelOverlap=True)
    _chart = alt.Chart(counts).mark_bar(color="#16899c").encode(
        x=alt.X("group:N", title="$axis", sort=None, axis=_labels),
        y=alt.Y("len:Q", title="Sample count", axis=alt.Axis(tickMinStep=1)),
        tooltip=["group:N", "len:Q"],
    )
    mo.ui.altair_chart(_chart.properties(width="container", height=240), chart_selection="point")
    return
"""

_GROUPS = {
    "exploration": ("Event type", 'filtered.select(pl.col("kind").alias("group"))'),
    "trades": ("Reported side", 'filtered.select(pl.col("side").alias("group"))'),
    "depth": (
        "Level updates by side",
        'filtered.select(pl.col("levels").explode().alias("group"))',
    ),
    "multi-instrument": ("Instrument ID", 'filtered.select(pl.col("instrument").alias("group"))'),
    "quality": ("System timestamp", 'filtered.select(pl.col("system_clock").alias("group"))'),
    "distribution": (
        "Unix second",
        'filtered.select((pl.col("timestamp") // 10**9).cast(pl.String).alias("group"))',
    ),
    "parameterized": (
        "Unix bucket start (s)",
        "filtered.select(\n"
        '        (pl.col("timestamp") // (seconds.value * 10**9) * seconds.value)\n'
        '        .cast(pl.String).alias("group")\n'
        "    )",
    ),
}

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
    for name, (title, objective) in _OBJECTIVES.items():
        descriptor = Descriptor(
            schema_version=1,
            template=Identity(
                name=name, version="1.0.0", category="research/notebooks", description=objective
            ),
            dependencies=Dependencies(python=["marimo", "polars", "altair"]),
        )
        cells = Template(_HEADER).safe_substitute(title=title, objective=objective)
        if name == "studies":
            cells += _STUDIES
        elif name != "blank":
            cells += Template(_PREVIEW).substitute(
                kind=name if name in {"trades", "depth"} else "All"
            )
            axis, values = _GROUPS[name]
            if name == "parameterized":
                descriptor.parameters["seconds"] = Parameter(
                    type="integer",
                    default=5,
                    minimum=1,
                    maximum=60,
                    description="Time bucket width in seconds",
                )
                cells += _BUCKET
            cells += Template(_AGGREGATE).substitute(
                axis=axis, values=values, extra=", seconds" if name == "parameterized" else ""
            )
        # Both setup paths are part of the template fingerprint.
        yield descriptor, "\0".join((cells + _FOOTER, _BOUND, _UNBOUND)).encode()


def selection_literal(selection: str, *, indent: int) -> str:
    """Preserve the exact reviewed JSON in adjacent Python string literals."""
    return "\n".join(
        " " * indent + repr(selection[i : i + 64]) for i in range(0, len(selection), 64)
    )


def render(
    source: bytes,
    project: str,
    reference: str,
    fingerprint: str,
    parameters: dict[str, Scalar],
    selection: str | None,
) -> str:
    cells, bound, unbound = source.decode().split("\0")
    setup = (
        Template(bound).substitute(selection=selection_literal(selection, indent=8))
        if selection
        else Template(unbound).substitute(project=repr(project))
    )
    provenance = dict(
        project=project, template=reference, fingerprint=fingerprint, parameters=parameters
    )
    metadata = pformat(provenance, width=84, sort_dicts=False).replace("\n", "\n    ")
    return Template(cells).substitute(provenance=metadata, inputs=setup)
