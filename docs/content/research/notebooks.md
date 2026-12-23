# Jupyter notebooks

Use JupyterLab to work with `.ipynb` files. In [Studio](../workflows/studio.md), select **Notebooks** and filter by project, editor or [environment](environments.md). Choose an existing file or create a notebook from a [template](templates.md). For reactive Python notebooks see [marimo](marimo.md).

In Studio, **Pin** keeps a notebook or project in the sidebar, and a project's **Open project in** starts an editor or terminal with its Python. See [find your tools](../workflows/studio.md#find-your-tools).

## Explore an existing publication

Choose the download for your data. Save it under your project's `notebooks/` directory and open it from Studio. You can also [launch a checkout-wide JupyterLab](getting-started.md#open-a-checkout-notebook). Each notebook asks for the publication or file to read.

| Notebook | Existing input | What it demonstrates |
| --- | --- | --- |
| [Normalized trades and depth](../examples/notebooks/normalized.ipynb) | A normalized trade or L2 depth file | Find files by event kind, inspect the schema, preview projected time-filtered rows |
| [Merged trades and depth](../examples/notebooks/merged.ipynb) | A combined merge such as the Bybit Quick Start output | Inspect logical streams, filter events, preview one partition, and use a projected lazy scan |
| [Converted valuations](../examples/notebooks/converted.ipynb) | A committed converted publication | Find outputs by quote currency, inspect valuation evidence, and preview exact values |

For integer nanosecond bounds, Decimal256, and projected scans, see [Arrow and Polars](arrow-polars.md). For the available selectors and reader options, see the [Python API reference](python-api.md).

## Open a project

After [creating a project](getting-started.md#start-a-local-research-project),
open it in [Studio](../workflows/studio.md) or start a managed project session from the terminal with the standard installation.

```bash
ft research open liquidity
```

This launches JupyterLab on loopback with the selected directory as its
server root. Use the normal Jupyter authentication flow and keep access
URLs private. Open `notebooks/exploration.ipynb` and choose **FinThesis Research**. The generated notebook starts with a Markdown prompt and an
empty code cell. Creation runs no code. If launch fails, the notebook
remains available to retry in an environment with JupyterLab installed.

To launch without opening a browser, add `--no-browser` and open the one-use local link within two minutes. The standard installation includes the managed editor and kernel.

The interactive command uses the terminal for the server session. Use `ft research open liquidity --notebook exploration.ipynb` to open that file in the managed environment, or [convert a copy](marimo.md#convert-a-copy) for marimo.
Use `--json` for non-interactive commands, including [study history and registered results](studies.md).

## Manage notebooks

- **Duplicate** keeps an independent copy in the same project. **Rename** and **Move** require an unused destination. Keep the original format or [convert a separate copy](marimo.md#convert-a-copy).
- A notebook that pins its original project can’t move directly. Choose **Edit → Save as Template**, review the code and select the inputs again in the destination project.
- Save your changes and stop the editor before moving or deleting a notebook. Deletion requires the exact filename. If the file changed during review, inspect the latest version before trying again.

To set a [Python environment](environments.md), use **Environments** in Studio. In the CLI, `--environment` on `ft research init` sets a project default and on `ft research notebook` assigns an individual notebook. On `ft research open` it applies only to that launch. Save your edits and stop the current Lab session before switching interpreters. For one launch with the standard interpreter, run

```bash
ft research open liquidity --notebook exploration.ipynb --environment standard
```

## Work in FinThesis Research

From **Notebooks** in Studio, open a Jupyter notebook or [create one from a selected dataset](../workflows/studio.md#create-and-open-a-notebook). The server starts at the project directory. Verify **FinThesis Research** in the kernel selector. The managed environment includes PyArrow, Polars and Optuna. Notebook trust and explicit cell execution still apply.

![JupyterLab running the FinThesis Research kernel with a reviewed ETHUSDT stream and one matching instrument ID](../assets/screens/lab-stream.webp)

*In this regression test, the setup cell reopened a reviewed trade stream. The next cell returned one instrument ID. The original [instrument namespace](../reference/data-formats/prepared-normalization.md#why-is-a-namespace-necessary) remains part of its identity.*

For a reviewed selection, the built-in `exploration` template samples the first file member of up to eight groups. It displays up to five matching instrument IDs from the first 4,096 physical rows per sampled member. An empty sample can miss events later in the file. Use a [projected query](querying.md) to investigate.

Try the editor in a scratch code cell.

```python
from pathlib import Path
import math

def scale(value: float, factor: float = 2.0) -> float:
    """Multiply a measurement by a scale factor."""
    return value * factor

print(scale(math.pi))
```

- **Completion and help** — Type `math.` and request completion with Ctrl+Space. Undo the partial expression. Hover over `scale`, request signature help inside the call or use **Go to Definition** on the call to locate its definition. The language server can inspect source before a cell runs. Runtime objects require a live kernel.
- **Diagnostics and formatting** — The unused `Path` import is deliberate. Inspect the Ruff diagnostic, remove that import and invoke the Ruff formatter from the command palette. Use Ruff import sorting when grouping imports. Check the edited cell before saving. A project can supply its own Ruff configuration.
- **Debugging** — Enable the debugger, set a breakpoint on the return line and explicitly run the cell. Inspect `value` and `factor`, then continue execution. Restarting a kernel clears its variables. Rerun the reviewed setup cell before reading data again.

Studio keeps Lab settings and workspaces under `~/.local/share/finthesis/lab/`, scoped to the checkout, project identity, registry and storage configuration. Choose a theme in Lab settings and return to the same project to reuse it. A different registry can open with fresh preferences. Keep the private profile directory restricted to your account.

If the kernel, diagnostics or formatter is missing, [check the installation and run a disposable smoke test](../workflows/studio.md#diagnose-and-repair). An import check cannot confirm that browser extensions loaded. Check the language server status in the editing session before relying on its suggestions.

## Reuse a notebook template

See [Templates](templates.md) to create and publish a template in Studio. For CLI import, validation and generation, use the standard installation. Without an explicit editor, `ft research notebook PROJECT NAME`
still creates an empty notebook without Lab dependencies. Preview a built-in notebook for the `liquidity` project.

```bash
ft template list --project liquidity
ft template show builtin:exploration
ft template validate builtin:exploration
ft --json research notebook liquidity study --template builtin:exploration --preview
```

Check the destination, template reference, fingerprint and cell count.
Copy the `preview` digest from the JSON response into the confirmation
command in place of `DIGEST`.

```bash
ft research notebook liquidity study --template builtin:exploration --confirm DIGEST
```

Preview writes nothing. Confirmation renders again and checks the same
project, path, source and inputs. Preview again after a change. Choose a
new name if the destination exists. The new notebook records the template
reference, fingerprint and resolved parameters under `metadata.finthesis`.
It remains editable even if the original template disappears.

### Import and select

Run these commands from the directory containing the source notebook. Keep the selected project in the same checkout.

```bash
ft template create flow --from ./analysis.ipynb
ft template create flow --from ./analysis.ipynb --project liquidity
ft template show project:research/notebooks/flow@1.0.0 --project liquidity
```

The first import copies a notebook into `research/templates/notebooks/`.
The second uses the selected project's `templates/` directory. Plain
`.ipynb` files and native marimo `.py` notebooks in either directory use their filename stem and version
`1.0.0`. Use a unique name, a scoped name like `workspace:flow`, or a
fully qualified reference. Multiple versions require an explicit version.
Repair duplicate identities before selection.

Imports infer the editor from the file. For marimo lookups and creation, select the editor explicitly.

```bash
ft template create signals --from ./analysis.py
ft template list --editor marimo
ft template validate workspace:signals --editor marimo
ft research notebook liquidity signals --editor marimo --template workspace:signals --preview
```

FinThesis checks for possible credentials and local absolute paths. Review the source, dependencies and dataset bindings yourself before sharing a copy. Automated checks can miss private information.

For Jupyter notebooks, import and generation preserve cell order, attachments, kernel
and language metadata, tags and slideshow settings. They remove saved
outputs, counters, widget state and transient metadata from the copy.
Review code before running it. These commands do not execute cells,
install packages or remove secrets embedded in source text.

### Declare inputs

For a versioned Jupyter template, put one notebook under `flow-v2/files/` and
the following `flow-v2/template.toml` in the same template root.

```toml
schema_version = 1

[template]
name = "flow"
version = "2.0.0"
category = "research/notebooks"

[parameters.symbol]
type = "string"
required = true

[parameters.window]
type = "integer"
minimum = 1
maximum = 100
default = 10
```

```bash
ft research notebook liquidity study2 --template workspace:flow@2.0.0 --param 'symbol="BTCUSDT"' --preview
```

Supply the same arguments on confirmation. Each `--param NAME=JSON`
sets one non-secret value. Types are `string`, `integer`, `float`,
`boolean` and `enum` (strings with an `allowed` list). Numeric bounds
are inclusive. Optional inputs without defaults are omitted. Parameters
generate a new leading Python cell named `forge-inputs` using literal
assignments. Reserve this cell ID in a Python template. Existing cells
remain unchanged.

Use simple names starting with an ASCII letter or digit and containing
letters, digits, hyphens or underscores. Parameter identifiers start
with an ASCII letter and follow Python naming rules. Use notebook format
4 through minor version 5. Each template file is limited to 8 MiB.
Discovery accepts up to 256 entries per root and 32 MiB in total.

<a id="read-a-selection-from-data"></a>

## Read a selection from Studio

In [Studio](../workflows/studio.md), select normalized, merged or converted data and choose
**Use in Research**. Choose JupyterLab. Review the project, Python template, members, file
coverage and interval before confirming. The displayed observed range
does not impose a time filter. The requested start is inclusive and
the end exclusive, in integer nanoseconds on the selected clock.

Review the generated notebook before running it. Its first cell
(`forge-data`) reopens the project by UUID and checks every input
against the reviewed registry and environment. Use the Lab environment
in the same checkout with access to that registry and its files.
The notebook stores the references and checks, without copying data
or connection credentials. Preview and creation do not execute cells.

After running the setup cell, `research_project` is the
[local project](python-api.md#open-a-research-project). Each entry of
`research_inputs` corresponds to one reviewed row in selection order.
For example, to inspect the first row's files individually, run

```python
for rows in research_inputs[0]:
    print(rows.request, rows.membership)
    display(rows.head(5, columns=["instrument_id"]))
```

A normalized row retains its selected primary file IDs in order.
Merged and converted entries each open the selected stream through
one publication or indexed output. No global ordering across files
is implied. If an input disappears, changes membership or cannot be
resolved unambiguously, reopening fails. Each registry read uses its
own transaction. Restart the kernel before retrying to avoid reusing
variables from an earlier successful run.

Reserve the cell ID `forge-data` and parameter names `research_project`
and `research_inputs` for this workflow. The optional `forge-inputs`
parameter cell follows the setup cell. Raw archives are unsupported.

## Compare study definitions offline

Use `forge.lab.optimization` to check a proposed change before opening
study storage. This example declares an hour of Bybit BTCUSDT trades starting one nanosecond after midnight UTC on October 27, 2026. It holds out the final ten minutes. The dataset label `bybit-btcusdt@1` is a versioned research reference you define. The comparison never opens the publication. Generate the
study UUID once and keep the exported definition for later comparisons.

```python
from uuid import UUID, uuid4
from forge.lab import Research, StreamRequest
from forge.lab.optimization import Input, Objective, Partition, StudyDefinition, compare

project = Research.open("liquidity")
start = 1793059200000000001
end = start + 3_600_000_000_000
selection = StreamRequest(
    stream_id="bybit.linear.perpetual.BTCUSDT.trades", kind="trades",
    start=start, end=end,
)
study = StudyDefinition(
    schema_version=1, project_id=UUID(project.project.id), study_id=uuid4(), revision=1,
    objectives=(Objective(name="error", revision="1", meaning="Mean absolute price error",
                          unit="USDT", direction="minimize"),),
    inputs=(Input(name="trades", dataset="bybit-btcusdt@1", selection=selection),),
    partitions=(Partition(name="holdout", start_ns=end - 600_000_000_000, end_ns=end),),
    workload="forecast@1", implementation="baseline@1", evaluation="held-out@1",
    environment="research@3", search_space="windows@2", constraints=None,
    sampler="random@1", pruner=None, seed=7, concurrency=1, storage="sequential@1",
    trial_ceiling=20,
)
saved = StudyDefinition.load(study.export())
requested = study.model_copy(update={"trial_ceiling": 30})
print(compare(saved, requested))
```

The expected outcome is `extension` with only `trial_ceiling` changed.
The ceiling counts total trials. Versioned references use `name@revision`
with letters, digits, dots, underscores or hyphens on each side.
Supply new references whenever the underlying definitions change.
Include software versions and policy settings in those referenced
definitions. The comparison reads no referenced files or backend.
Use exact integer nanoseconds and half-open intervals. Keep objectives,
inputs and partitions in order. The SHA-256 `digest` covers the entire
export, including the budget.

A different project or study gives `foreign`, a new definition revision
gives `revision`, and an identical declaration gives `equal`. Other
changes give `incompatible`, including a smaller budget. The
`differences` tuple lists changed fields. Invalid declarations raise
validation errors. This check provides no evidence of trial history,
optimizer state, scientific validity or deterministic continuation.

### Reopen a pinned study definition

To keep the declaration from the previous example, publish it once. The file is the canonical export, up to 4 MiB, under
`research/.experiments/<project UUID>/studies/<study UUID>/definition.json`.
Publication requires exclusive directory rename. Retrying the identical
declaration is safe. A conflicting declaration or unexpected directory
contents cause an error.

```python
from forge.lab.optimization import baselines

digest = baselines.create(project, study)
project_id = project.project.id
study_id = str(study.study_id)
print(project_id, study_id, digest)
```

Record these three values independently in your research notes. After
restart, restore them as strings. Use the retained digest to detect
changes even when the file contains a different valid declaration.

```python
from uuid import UUID
from forge.lab import Research
from forge.lab.optimization import baselines

project = Research.open(project_id)
original = baselines.reopen(project, UUID(study_id), digest=digest)
proposal = original.model_copy(update={"trial_ceiling": 30})
decision = baselines.preflight(project, UUID(study_id), proposal, digest=digest)
print(decision.outcome)
```

This example prints `extension`. Both reads leave the original ceiling
at 20. They create no trial database and run no objectives.

## Inspect studies and registered results

Select the project in [Studio](studies.md#inspect-history-in-studio). Local snapshots can exist without registration. For registered results, use **Set baseline** on one record and **Compare** on another in the same project and registry.

<a id="try-synthetic-data"></a>

## Developer regression files

The [dataset inspection notebook](../examples/notebooks/dataset_inspection.ipynb) and [fixture builder](../examples/notebooks/dataset_fixtures.py) exercise stream filtering in an isolated test directory. Keep both files together for regression checks. The [captured result](../assets/screens/notebook.png) comes from that test.
