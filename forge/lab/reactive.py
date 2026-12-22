"""Curated marimo source. The gallery and the generated file share the same cell definitions."""

from collections.abc import Iterator
from pprint import pformat
from string import Template

from forge.shared.templates import Dependencies, Descriptor, Identity, Parameter, Scalar

PRIMARY_TEMPLATES = ("blank", "exploration", "optimize")

_OBJECTIVES = {
    "blank": (
        "Blank notebook",
        "Start a clean notebook connected to your workspace.",
    ),
    "exploration": (
        "Explore dataset",
        "Load a dataset lazily with Polars and inspect instruments and events.",
    ),
    "optimize": (
        "Optimize and track",
        "Run an Optuna parameter study and log trials to local MLflow.",
    ),
    "dataset-inspection": (
        "Dataset inspection",
        "Read a publication, its streams, partitions and lineage.",
    ),
    "pipeline": (
        "Historical data pipeline",
        "Review a local recipe and plan before downloading data.",
    ),
    "cross-exchange": (
        "Cross-exchange research",
        "Compare aligned trade prices by venue, base and quote.",
    ),
    "trades": (
        "Trade analysis",
        "Compare side, price, base size and frequency within each stream.",
    ),
    "depth": (
        "Order book inspection",
        "Inspect levels and replay compatible snapshots and absolute updates.",
    ),
    "quality": (
        "Data quality and integrity",
        "Compare observed clock availability. Bounds do not prove continuous coverage.",
    ),
    "distribution": ("Event distribution", "How are events distributed across UTC seconds?"),
    "multi-instrument": (
        "Multi-instrument research",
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

BOUND = """@app.cell
async def _():
    from forge.lab.handoff import reopen as _reopen

    research_project, research_inputs = await _reopen(
$selection
    )
    return research_inputs, research_project
"""

UNBOUND = """@app.cell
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
        _identity = _rows.membership if _kind == "trades" else {}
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
                "venue": _row.get("exchange") or _identity.get("exchange"),
                "quote": _identity.get("quote_asset"),
                "base": _identity.get("base_asset"),
                "quantity_base": (
                    str(_trade["quantity_base"])
                    if _kind == "trades" and _trade.get("quantity_base") is not None else None
                ),
                "kind": _kind,
                "clock": _clock,
                "timestamp": _timestamp,
                "system_clock": "Missing" if _row.get("system_timestamp_ns") is None else "Present",
                "side": _trade.get("side") if _kind == "trades" else None,
                "price": (
                    str(_trade["price"])
                    if _kind == "trades" and _trade.get("price") is not None else None
                ),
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
    "dataset-inspection": ("Stream", 'filtered.select(pl.col("stream").alias("group"))'),
    "cross-exchange": (
        "Venue",
        'filtered.select(pl.col("venue").fill_null("Unknown").alias("group"))',
    ),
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

_INSPECTION = """
@app.cell
def _(mo):
    discover = mo.ui.button(value=0, on_click=lambda n: n + 1,
                            label="List local merged publications")
    mo.hstack([discover])
    return (discover,)


@app.cell
async def _(discover, mo, research_project):
    mo.stop(not discover.value)
    _page = await research_project.market.find_registered(operation="merge", limit=20)
    _choices = [str(_p["publication_id"]) for _p in _page["publications"]]
    mo.stop(not _choices, mo.md("No merges yet. Start in Studio → Workflows → Pipeline."))
    publication = mo.ui.dropdown(_choices, label="Inspect a registered merge separately")
    mo.hstack([publication])
    return (publication,)


@app.cell
async def _(mo, publication, research_project):
    mo.stop(not publication.value)
    _dataset = await research_project.market.open_registered(publication_id=int(publication.value))
    mo.vstack([
        mo.md("### Streams and observed coverage"),
        _dataset.streams().head(24),
        mo.plain_text(str(_dataset.schema())[:2048]),
        mo.plain_text(str(_dataset.partitions()[:5])[:2048]),
        mo.plain_text(f"Integrity: {_dataset.integrity} · {_dataset.integrity_scope}"),
        mo.plain_text(str(_dataset.lineage())[:2048]),
        _dataset.head(8, input_rows=4096),
    ])
    return
"""

_PIPELINE = """
@app.cell
def _(mo):
    from forge.workflows import Workflows

    ft = Workflows.open()
    _names = list(ft.recipes("pipeline"))
    mo.stop(not _names, mo.md("Create a pipeline in Studio → Workflows."))
    recipe = mo.ui.dropdown(_names, label="Acquire, normalize, merge and optionally convert")
    mo.hstack([recipe])
    return ft, recipe


@app.cell
async def _(ft, mo, recipe):
    mo.stop(not recipe.value)
    pipeline = ft.load("pipeline", recipe.value)
    (await pipeline.validate()).require_success()
    plan = await pipeline.plan()
    mo.vstack([mo.plain_text(pipeline.to_toml()), mo.json(plan.report.get("stages", {})),
               mo.plain_text(str(plan.blockers))])
    return pipeline, plan


@app.cell
def _(mo, plan):
    mo.stop(plan.status != "planned", mo.md("Resolve blockers before running."))
    run = mo.ui.button(value=0, on_click=lambda n: n + 1, kind="warn",
                       label="Download archives, run Engine and register results")
    consumed = [0]
    mo.hstack([run])
    return consumed, run


@app.cell
async def _(consumed, ft, mo, pipeline, run):
    mo.stop(run.value <= consumed[0])
    consumed[0] = run.value
    result = await pipeline.run()
    mo.stop(result.status != "completed", mo.md(f"Inspect run {result.run_id} in Studio."))
    mo.stop(len(result.output_refs or result.publication_ids) != 1,
            mo.md("Choose the result in Studio → Datasets to review individual outputs."))
    dataset = await ft.open_dataset(result)
    dataset.streams().head(12)
    return dataset, result
"""

_TRADES = """
@app.cell
def _(filtered, mo, pl):
    _trades = filtered.filter(pl.col("kind") == "trades")
    mo.stop(_trades.is_empty(), mo.md("Choose a trade stream."))
    _sizes = _trades.group_by("stream", "instrument", "side", "price", "quantity_base").len()
    _frequency = _trades.group_by("stream", "instrument", pl.col("timestamp") // 10**9).len()
    mo.vstack([mo.md("### Price and base size frequencies"), _sizes.head(32),
               mo.md("### Count by Unix second"), _frequency.sort("timestamp").head(32)])
    return
"""

_DEPTH = """
@app.cell
def _(mo, research_inputs):
    from decimal import Decimal, localcontext

    _rows = next((_r for _g in research_inputs for _r in _g if _r.request.kind == "depth"), None)
    mo.stop(_rows is None, mo.md("Choose depth in a merged timeline."))
    _book = {"bid": {}, "ask": {}}
    _previous = None
    _snapshots = []
    _valid = False
    # Rebuild only from initialization events, never from an arbitrary interval start.
    with localcontext() as _ctx:
        _ctx.prec = 100
        for _row in _rows.head(64, input_rows=4096).iter_rows(named=True):
            _event = _row.get("depth") or _row
            _op = _event.get("source_operation")
            _first = _event.get("sequence_start")
            _last = _event.get("sequence_end")
            _initial = _event.get("event_boundary") == 1 and _op == 0
            if _initial:
                _book = {"bid": {}, "ask": {}}
                _valid = True
            elif _op != 1 or _previous is None or _first != _previous + 1:
                _valid = False
            _previous = _last
            if not _valid:
                continue
            for _level in _event.get("changes", []):
                _side, _price, _size = _level["side"], _level["price"], _level.get("quantity_base")
                if _side not in _book or _size is None or _size < 0:
                    _valid = False
                    break
                if _size:
                    _book[_side][_price] = _size
                else:
                    _book[_side].pop(_price, None)
            if _valid and _book["ask"] and _book["bid"]:
                _snapshots.append({
                    "event": "snapshot" if _initial else "absolute update",
                    "sequence": str(_last),
                    "spread": str(min(_book["ask"]) - max(_book["bid"])),
                    "bid base": str(sum(_book["bid"].values(), Decimal(0))),
                    "ask base": str(sum(_book["ask"].values(), Decimal(0))),
                })
    mo.stop(not _snapshots, mo.md(
        "No two-sided snapshot with base quantities in this prefix. Inspect the event index."
    ))
    mo.vstack([mo.md("First selected depth stream · snapshots and consecutive absolute updates "
                     "only. Relative and bounded updates require the Engine reconstruction rules."),
               mo.ui.table(_snapshots)])
    return
"""

_QUALITY = """
@app.cell
def _(mo, research_inputs):
    _checks = []
    for _group in research_inputs[:8]:
        for _rows in _group[:1]:
            _clock = _rows.request.time_field
            _slice = _rows.head(128, input_rows=4096)
            _times = _slice[_clock].drop_nulls()
            _checks.append({
                "stream": _rows.request.stream_id,
                "missing clock": _slice[_clock].null_count(),
                "backward times": int((_times.diff() < 0).sum()),
                "repeated timestamps": len(_times) - _times.n_unique(),
                "membership evidence": str(_rows.membership.get("membership_evidence")),
            })
    mo.stop(not _checks)
    mo.vstack([mo.ui.table(_checks), mo.md(
        "A repeated timestamp does not prove a duplicate. Consult the normalization manifest "
        "for reconciliation counts and integrity outcomes. Check specification provenance in "
        "Datasets before treating inferred units as historical evidence."
    )])
    return


@app.cell
def _(mo, research_inputs):
    mo.stop(not research_inputs)
    evidence = mo.ui.button(value=0, on_click=lambda n: n + 1,
                            label="Inspect integrity and specifications for the first input")
    mo.hstack([evidence])
    return (evidence,)


@app.cell
async def _(evidence, mo, research_inputs, research_project):
    from forge.lab.research import RegisteredSource, open_source

    mo.stop(not evidence.value)
    _ref = research_inputs[0][0].source
    mo.stop(not isinstance(_ref, RegisteredSource), mo.md("Select registered data in Studio."))
    _dataset = await open_source(research_project.market, _ref)
    _specs = _dataset.lineage().get("registry_specifications", [])
    mo.vstack([
        mo.plain_text(f"Recorded integrity: {_dataset.integrity} · {_dataset.integrity_scope}"),
        mo.plain_text(f"Manifest SHA-256: {_dataset.manifest_sha256}"),
        mo.ui.table(_specs[:20]) if _specs else mo.md(
            "No specifications returned. Trace the upstream normalization in Datasets."
        ),
    ])
    return
"""

_COMPARE = """
@app.cell
def _(filtered, mo, pl):
    _trades = filtered.filter(pl.col("kind") == "trades").drop_nulls([
        "quote", "base", "venue", "price"
    ])
    mo.stop(_trades.is_empty(), mo.md("Choose trade streams with recorded base and quote assets."))
    prices_by_second = _trades.sort("timestamp", maintain_order=True).group_by(
        "clock", "base", "quote", pl.col("timestamp") // 10**9, "venue", "instrument", "stream"
    ).agg(pl.col("price").last(), pl.len())
    mo.vstack([mo.md("### Last sampled price per UTC second\\n"
                     "Compare only like clocks, contract terms, bases and quotes. "
                     "No forward fill or implicit currency conversion."),
               prices_by_second.sort("timestamp", "quote", "venue").head(48)])
    return (prices_by_second,)
"""

_STUDY_LINKS = """
@app.cell
def _(mo, research_project, seconds):
    from forge.lab.optimization import baselines

    _page = baselines.discover(research_project, limit=10)
    mo.accordion({"Record with your experiment": mo.json({
        "bucket_seconds": seconds.value, "project": research_project.project.id,
        "study_digests": [_s["digest"] for _s in _page["studies"]],
    })})
    return
"""


_BLANK = '''import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


$inputs


@app.cell
def _():
    import marimo as mo

    return (mo,)


if __name__ == "__main__":
    app.run()
'''

_EXPLORE_HEADER = '''import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import polars as pl
    return mo, pl


$inputs

@app.cell
def _(research_inputs):
    # Inspect the selected stream schema and bounded sample lazily.
    selected = research_inputs[0][0] if research_inputs else None
    schema = selected.membership if selected is not None else {}
    schema
    return schema, selected


@app.cell
def _(pl, selected):
    sample = (
        pl.DataFrame(selected.head(25))
        if selected is not None
        else pl.DataFrame()
    )
    sample
    return (sample,)


@app.cell
def _():
    # Continue your analysis here.
    analysis_notes = ""
    return (analysis_notes,)


if __name__ == "__main__":
    app.run()
'''

_OPTIMIZE = '''import marimo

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
    # Define your objective using the selected dataset and trial parameters.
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
'''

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
        if name == "blank":
            descriptor = Descriptor(
                schema_version=1,
                template=Identity(
                    name=name, version="1.0.0", category="research/notebooks", description=objective
                ),
                dependencies=Dependencies(python=["marimo"]),
            )
            yield descriptor, "\0".join((_BLANK, BOUND, UNBOUND)).encode()
            continue
        if name == "exploration":
            descriptor = Descriptor(
                schema_version=1,
                template=Identity(
                    name=name, version="1.0.0", category="research/notebooks", description=objective
                ),
                dependencies=Dependencies(python=["marimo", "polars"]),
            )
            yield descriptor, "\0".join((_EXPLORE_HEADER, BOUND, UNBOUND)).encode()
            continue
        if name == "optimize":
            descriptor = Descriptor(
                schema_version=1,
                template=Identity(
                    name=name, version="1.0.0", category="research/notebooks", description=objective
                ),
                dependencies=Dependencies(python=["marimo", "optuna", "mlflow"]),
            )
            yield descriptor, "\0".join((_OPTIMIZE, BOUND, UNBOUND)).encode()
            continue
        descriptor = Descriptor(
            schema_version=1,
            template=Identity(
                name=name, version="1.0.0", category="research/notebooks", description=objective
            ),
            dependencies=Dependencies(python=["marimo", "polars", "altair"]),
        )
        cells = Template(_HEADER).safe_substitute(title=title, objective=objective)
        if name == "pipeline":
            cells += _PIPELINE
        elif name == "studies":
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
            cells += {
                "dataset-inspection": _INSPECTION,
                "cross-exchange": _COMPARE,
                "multi-instrument": _COMPARE,
                "trades": _TRADES,
                "quality": _QUALITY,
                "depth": _DEPTH,
                "parameterized": _STUDY_LINKS,
            }.get(name, "")
        # Both setup paths are part of the template fingerprint.
        yield descriptor, "\0".join((cells + _FOOTER, BOUND, UNBOUND)).encode()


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
    return Template(cells).safe_substitute(provenance=metadata, inputs=setup)
