# Studies and registered results

Use the [research environment](environments.md) on Linux. Project files live in `research/<name>/`. Local studies and snapshots share `research/.experiments/<project UUID>/`, so they follow the project identity across [migration](migration.md). Registered results live
in a selected SQLite registry. Only registration and registered reads
in this workflow require a database.

## Inspect history in Studio

Select the project in [Studio](../workflows/studio.md) and match its UUID. Choose the view according to where the evidence lives.

| View | What it checks |
| --- | --- |
| Studies → View trials | Reads the selected definition and an inactive study’s persisted trial history. Close the writer first. A declaration alone contains no trials. |
| Results → Local snapshots | Lists local manifests. Select **Verify files** to check retained artifacts and inspect changes in external evidence. |
| Results → Registered | Reads results from the displayed registry. Choose **Inspect** for one record or **Set baseline** on one and **Compare** on another in the same project. |

History pages show up to 25 entries. Check the next page and any scan warnings before treating a result as absent. Matching metrics alone cannot establish that inputs and evaluation settings agree. Compare the recorded definitions and missing evidence separately. Inspection leaves studies inactive and never registers a snapshot.

## Start from a reviewed project

To reuse selected project files, review their contents for secrets and
untrusted code first. In the example, `starter` is a directory containing
a README and a helper module. Choose a new destination name.

```bash
ft template create starter --from ./starter --include README.md --include src/helper.py
ft template validate starter
ft --json research init copy --template starter --preview
ft research init copy --template starter --confirm DIGEST
```

Replace `DIGEST` with the preview's `preview` field after checking the
reference, fingerprint, destination and files. If the template declares
parameters, repeat the same `--param NAME=JSON` arguments on both calls.
Changes require a new preview. The copy gets a fresh UUID and records
the resolved parameters and source fingerprint in `generation.json`.

The shared bundle directory is `research/templates/projects/`. Use [notebook templates](templates.md) for individual marimo or Jupyter notebooks.

A bundle accepts `README.md`, Python helpers directly in `src/`, example
TOML files ending in `.example.toml` directly in `config/` and `.ipynb` notebooks
directly in `notebooks/` or `templates/`. Import strips notebook execution
state and outputs. Both source and cleaned files must fit the 8 MiB
per-file limit. Names of notebooks in `templates/` must start with an
ASCII letter or digit and use at most 96 letters, digits, underscores
or hyphens before the extension. Renaming a bundle directory does not
change its declared name or version. Duplicate identities and imports
that exceed the inventory limits are rejected.

Remove project-specific `forge-data` setup cells from the copy before import. Review the code before running it.

## Run and reopen a local study

Start with the [Bybit study declaration](notebooks.md#compare-study-definitions-offline) in a `liquidity` project. Before querying prices, choose a time bucket for displaying about 30 complete intervals in the holdout window. This short Optuna exercise uses only the declared start and end times. It demonstrates saving and resuming a study. A good score says nothing about market coverage or predictive accuracy.

Run this block once in the same notebook. It creates a separate study with its own objective and UUID.

```python
from uuid import uuid4
from forge.lab.optimization import Objective
from forge.lab.optimization.sessions import open_study

holdout = study.partitions[0]
duration_ns = holdout.end_ns - holdout.start_ns

def error(trial):
    width_ns = trial.suggest_int("bucket_seconds", 5, 60) * 1_000_000_000
    return abs(duration_ns // width_ns - 30)

demo = study.model_copy(update={
    "study_id": uuid4(), "workload": "holdout-buckets@1",
    "implementation": "whole-buckets@1", "search_space": "seconds-5-60@1",
    "evaluation": "target-30@1",
    "objectives": (Objective(
        name="error", revision="1", meaning="Absolute deviation from 30 complete intervals",
        unit="buckets", direction="minimize",
    ),),
})
digest = demo.digest
print(demo.export(), digest)
with open_study(project, demo) as session:
    session.optimize(error, n_trials=2)
```

Retain the export, digest, source, data and software versions independently.
On restart, restore `demo` with `StudyDefinition.load(export)`, restore
`digest` and reopen the same project. Restore the objective and its inputs.
Keep the same Optuna version. Run this block once to add two trials and
capture the selected values.

```python
with open_study(project, demo, resume_digest=digest) as session:
    session.optimize(error, n_trials=2)
    selected = session.selection(session.study.best_trial.number, method="minimum error")
print(selected)
```

Close the writer before inspecting history. Substitute the retained study
UUID and digest in the last command.

```bash
ft --json research studies liquidity
ft --json research trials liquidity STUDY_UUID --digest DIGEST --limit 2 --offset 2
```

Listings use a default page size of 25, with a maximum of 100. Follow
`next_offset` for studies and trials. A truncated inventory reached the
directory scan limit. A missing effective ceiling can indicate unavailable
dependencies, storage damage or a busy study. Check `issues` and close any
writer before retrying.

Persistent `sequential@1` studies use local SQLite and one writer.
A higher total trial ceiling is the only supported extension. Keep using
the original digest. Failed and pruned trials count toward the ceiling.
A trial queued with `session.study.enqueue_trial` reserves a slot. The
next call to `session.optimize` consumes queued slots first, including on
resume. For example, with one trial left, queue one candidate and request
`n_trials=1`. Native Optuna operations can exceed the ceiling. Keep them
within budget to preserve managed resume and selection.
The seeded sampler restarts with the seed plus the stored trial count
modulo 2³². A resumed sequence may differ from uninterrupted execution.

If initial creation stopped before storage publication, retry the same
declaration without a resume digest. After an abrupt SQLite writer exit,
keep `trials.db` and `trials.db-journal` together. Read-only inspection may
be unavailable until recovery. Close all writers and resume the original
study with its saved digest. After verifying the declaration and file
identities, the exclusive session lets SQLite roll back any unfinished
transaction before checking the Optuna backend. Never delete the journal
to force a restart.

If trials remain unresolved, inspect
`session.interrupted` before optimizing again. Reconcile each trial with
its actual outcome or use `session.fail_interrupted(number)` to mark a
failed attempt. Use native Optuna handles only inside the session.

## Track experiments with MLflow and Optuna

Standard Studio installations include `mlflow`, `optuna-integration[mlflow]`, and `optuna-dashboard`. For minimal CLI installs, add them with:

```bash
uv sync --project forge --extra tracking
```

In Studio, clicking **Experiments → MLflow** launches the native MLflow UI backed by isolated per-environment SQLite and artifact storage under `data/tracking/{testing,production}/`. Clicking **Experiments → Optuna** opens the native Optuna Dashboard against a consistent read-only snapshot of a managed study (`research/.experiments/<project UUID>/studies/<study UUID>/optuna/trials.db`), protecting active writers and trial budgets. Service status, storage paths, and restart/stop controls live under **System → Diagnostics → Research services**. Managed notebooks automatically inherit `MLFLOW_TRACKING_URI`, `MLFLOW_ARTIFACT_ROOT`, and `FINTHESIS_TRACKING_DIR`.

Retained **Studies** and **Results** views remain available as read-only provenance records.

## Register a selected result

Registration is explicit. First publish a snapshot. Preserve the run
UUID, digest and selection for a possible retry.

```python
from forge.lab.tracking import Metric, prepare, publish

run = uuid4()
snapshot = publish(project, prepare(project, run, metrics={
    "error": Metric(value=selected.objectives[0], unit="buckets",
                    meaning="Absolute deviation from 30 complete intervals"),
}))
snapshot_digest = snapshot.manifest["sha256"]
print(run, snapshot_digest)
```

Open a notebook in the testing environment with a current testing registry. The following cell writes one result.
Check the target before running it. Supply only nonsecret version strings.

```python
import optuna
from forge.shared.database.connection import database_connection, database_dsn

dsn = database_dsn(project.paths.root, testing=True)
async with database_connection(dsn, testing=True) as connection:
    record = await project.register_result(
        connection, run, digest=snapshot_digest, selection=selected,
        environment={"optuna": optuna.__version__},
    )
print(record["result_id"])
```

Close the study before registering. `record["payload"]["selection"]["completed"]`
counts completed trials at selection. The separate `trial_observation`
in the payload records the baseline digest and completed count observed
during first registration. Failed and pruned trials stay outside this
count. For in-memory studies, busy or missing storage, or missing Optuna,
the observation is unavailable and its count is null. A mismatched study
or trial fails verification. Older records can lack this observation.
Comparisons flag missing registration counts in `missing_evidence`.

An identical retry returns the same registered identity and observation,
even after later trials. Conflicting
evidence for the same project and run is rejected. Artifact files remain
local. `ft research snapshots liquidity RUN_UUID` verifies local files.
The local snapshot keeps its original unregistered label after registration.
CLI inspection masks credential-like field names in text and JSON. This
changes only the display. Never save credentials in a snapshot.

## Compare registered results

Substitute result UUIDs from the testing registry. Use `--offset` and
`--limit` to page through results. Keep the environment selector explicit.
The CLI defaults to production for registry commands.

```bash
ft --json research results liquidity --testing
ft --json research result RESULT_UUID --testing
ft --json research compare RESULT_UUID OTHER_UUID --testing
```

Check the selected environment before comparing results. Local studies and snapshots can exist independently of a registered result.

Inspection verifies the stored registration, snapshot digest and typed
values before presenting them. It cannot verify current artifact bytes.
Confirm the registry identity and compare input fingerprints, metric
definitions, evaluation methods and missing evidence before interpreting
differences. The comparison separates run parameters from selected trial
parameters, constraint outcomes and study definition changes. A missing
trial parameter differs from a recorded null value. Boolean, integer and
floating-point values retain distinct types. The CLI masks fields
with credential-like names.
For a browser comparison, [choose a baseline in Studio](#inspect-history-in-studio).

For an intentional repeat, start a separate run and pass
`reproduced_from=UUID(previous_result_id)` at registration. This records
the relationship. The comparison shows each side's `reproduced_from`
and whether either directly names the other in `directly_related`.
Independent reproduction still requires separate
verification of code, data, execution and outputs.

## Review template requirements

A managed project or notebook template can declare requirements in
`template.toml`. Each list permits up to 32 short descriptions of at
most 160 characters each. Use nonsecret declarations only.

```toml
[dependencies]
python = ["polars>=1"]
rust = ["serde 1"]
capabilities = ["normalized trades"]
project_types = ["research"]
minimum_schema = 1
```

Preview shows the requirements and resolved parameters, including defaults.
Only template schema 1 is supported. Review compatibility yourself. Forge
does not check the environment, import modules or install dependencies
from these declarations. Changing requirements invalidates confirmation.

The CLI template importer rejects a Jupyter notebook with a reserved `forge-data` setup cell. Make a separate copy, remove that project-bound
cell yourself and review the remaining code before importing. To attach
a new selection, use **Use in Research** from **Datasets**.
