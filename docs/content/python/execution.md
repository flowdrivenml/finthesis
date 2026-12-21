# Monitor, recover and read outputs

Use `ft` and `recipe` from [the first pipeline](index.md). Processing and reading are separate operations. Opening a registered publication never calls the acquisition provider.

## Run in a notebook

In JupyterLab, keep the setup, plan and execution in separate cells. In marimo, use a run button in a cell that depends on the reviewed recipe. Keep the editor's automatic execution on open disabled. Confirm the plan each time a parameter changes.

```python
import marimo as mo

mo.stop(plan.status != "planned" or bool(plan.blockers))
start_run = mo.ui.button(
    value=0, on_click=lambda count: count + 1, label="Run reviewed pipeline"
)
consumed = [0]
start_run
```

Consume each click before awaiting work. Re-evaluating the cell after an error then requires a new click. A progress callback should return promptly. Retain the latest event instead of accumulating an unbounded history.

```python
mo.stop(start_run.value <= consumed[0])
consumed[0] = start_run.value
from collections import deque
latest = deque(maxlen=1)
result = await recipe.run(progress=latest.append)
(result.status, result.run_id)
```

For the reviewed workflow from Studio, choose **View Python** on a saved recipe. Check the registry, TOML and requested operation before creating a notebook. This reproduces a workflow. To investigate an existing result, choose **Use in Research** from Datasets instead. It retains the reviewed streams and interval and reopens them without running the pipeline.

## Open a native monitor

On a local desktop, pass `monitor="terminal"` when you want to inspect Rust processing in a separate terminal window. The notebook keeps control of the task. This example starts a reviewed pipeline in JupyterLab. Run it **in place of** the execution cell above. In marimo, keep the button guard and change just the `recipe.run(...)` call.

```python
from collections import deque

latest = deque(maxlen=1)
result = await recipe.run(monitor="terminal", progress=latest.append)
print(result.status, result.run_id, result.warnings)
```

The monitor runs on the computer executing Python. Press `q` or Ctrl+C in that window to detach. To stop the computation, cancel the owning Python task and await cleanup. If the viewer cannot start, the task can continue. Check `result.warnings`, progress or [retained evidence](#inspect-and-recover) before retrying.

Use `await ft.resume(run_id, monitor="terminal")` to watch remaining work when resuming an interrupted pipeline. To [monitor a standalone operation](api.md#execute-and-inspect), pass the same keyword on execution. Keep the default `monitor=None` for headless work.

## Cancel a task

For a long operation in a script or JupyterLab, keep its task handle. The following example asks a pipeline to stop after preparing normalization.

```python
import asyncio
from collections import deque

events = deque(maxlen=20)
task = asyncio.create_task(
    recipe.run(progress=events.append, stop_after="normalize.prepare")
)
```

Inspect `list(events)` in a separate cell. To interrupt a running task, cancel it once and wait for cleanup before launching another writer.

```python
if not task.done():
    task.cancel()
try:
    outcome = await task
except asyncio.CancelledError:
    print("Inspect retained evidence before retrying.")
else:
    print(outcome.status, outcome.run_id)
```

## Inspect and recover

```python
recent = await ft.runs.list(operation="pipeline", limit=5)
for item in recent:
    print(item.run_id, item.status)
```

For a selected `run_id` from this registry, read `await ft.runs.report(run_id)` and `await ft.runs.logs(run_id)`. A missing report alone cannot establish execution failure. Use the parent pipeline report for prepared jobs and stage evidence. A stage may have no independent logical run.

After resolving the cause, use `await ft.resume(run_id)` for a resumable pipeline. For a verified standalone publication with incomplete registration, use `await ft.register("normalize", intent)` or `await ft.register("merge", intent)` with the retained execution intent path. Confirm the inputs and files still match. See [run inspection](../workflows/inspection/runs.md) and [maintenance](../maintenance/publications.md).

## Read a publication

Use `publication_id` from `result.publication_ids` in the original registry. Inspect lineage for one primary file with `await ft.datasets.inspect("lineage", file_id=file_id)`. Use `await ft.datasets.open(output_ref=ref)` for an indexed conversion.

```python
publication = await ft.datasets.open(publication_id=publication_id)
trades = publication.query(data_type="trades")
lazy = trades.scan(columns=["event_timestamp_ns", "instrument_id", "stream_id"])
print(lazy.limit(10).collect())
for batch in trades.batches(batch_size=1024, input_rows=20_000):
    print(batch.schema)
    break
```

To review the historical assumptions preserved at registration, inspect the
source publication evidence. Earlier publications and filesystem-only
handles can lack this registry information.

```python
for item in publication.lineage().get("registry_specifications", ()):
    print(item["identity_key"], item["kind"], item["evidence_id"])
```

`historically_verified` and `historical_declaration` distinguish verified
evidence from declarations. `catalogue_inferred` and
`reference_contract_inferred` identify assumptions from a catalogue
observation or a compatible reference contract. Inspect `valid_from`,
`valid_to`, `reference_instrument` and `fingerprint` before comparing
research results. An unresolved specification blocks the affected input.

Keep Decimal256 values in Arrow for exact arithmetic. Only project compatible columns into Polars. Check [coverage](../concepts/time.mdx) independently of a successful read. See [Arrow and Polars](../research/arrow-polars.md).
