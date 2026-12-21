<a id="inspect-execution-history"></a>

# Inspect a run

Find the [Bybit Quick Start](../../getting-started/quickstart.md) in Forge history, check which stages finished and follow the merged output to its Parquet files. For an interrupted run, start with the last recorded stage before you decide whether to resume.

<a id="find-the-run-and-read-its-lifecycle"></a>

## Find a run

Use **Default** for the Quick Start. The selector resets to **Default** on each page. For a testing run, select **Testing** again on each page to add `--testing` to its inspection commands. The two [SQLite registries](../../getting-started/installation.md#select-a-sqlite-registry) have separate histories. The same numeric publication or file ID can identify different objects in each.

```bash registry
ft runs list --operation pipeline --recipe bybit_quickstart --limit 5
```

Match the start time and recipe to your invocation. Copy the full **Run ID**, including the `pipeline-` prefix, into each `RUN_ID` placeholder. Duration appears when both timestamps are recorded.

In [Studio](../studio.md#review-a-workflow), use **Runs** to inspect indexed history. A Studio operation ID refers to work owned by the current server. Use the persisted **Run ID** for later CLI inspection when one is available. Review **Report**, **Diagnostics** and **Logs** separately. If a bounded view omits evidence, inspect the retained source in the terminal workspace.

If you see `No runs match these filters.`, check the checkout and registry first. Broaden the search to recent operations, or look for a standalone normalization run.

```bash registry
ft runs list --limit 20
ft runs list --operation normalize --limit 10
```

## Understand the outcome

```bash registry
ft runs show RUN_ID
```

Read **Recorded status** alongside the action and attempts. A successful preparation can leave a job ready to execute. A successful acquisition can leave verified raw archives ready for normalization. A record marked `running` cannot tell you whether the process is still alive. [Run lifecycle](../../reference/cli/runs.md#run-lifecycle)

For a new Merge job, preparation selects the inputs. The Engine executes the job and commits the output. Forge checks the physical publication and registers it in SQLite. Select a case to see what the evidence permits you to do next.

```flow
run-outcomes
```

## Identify the stage that stopped

```bash registry
ft runs report RUN_ID
```

In **Stages**, compare **State**, **Recorded phase** and **Outcome**. Start with the first unresolved stage. A pending Merge after blocked normalization tells you to investigate normalization. For the Bybit example the last expected stage is Merge. Conversion runs only when configured.

Stay with the **parent pipeline ID**. Acquisition has its own child run. Processing stages can retain preparation artifacts and Engine execution IDs without a separately indexed child run. An empty **Child run ID** for Merge does not establish that Merge was skipped.

![Forge pipeline report showing a completed run of the tiny recipe](../../assets/screens/run.png)

*This synthetic Binance spot run in the testing registry includes Conversion. Open **Stages** to see how each step finished.*

## Read logs and reports

```bash registry
ft runs logs RUN_ID --limit 25
ft runs report RUN_ID --section diagnostics
```

Logs show events from the start of the event file or bounded tails of named Engine and validation streams. Timestamps, levels and stage information depend on the producer. Reports can identify inputs, blockers, committed outputs, verification and registration. Either source may be absent for historical or interrupted runs.

Here is an excerpt from `runs report` captured with a synthetic interrupted attempt in an isolated testing registry. The fixture recorded an outcome without executing a pipeline.

```output
Attempt number  1
Stage           Retained attempt outcome
Outcome         ! INTERRUPTED

Diagnostics
  Inspect retained diagnostics.
  Detailed operation evidence is unavailable in this retained attempt outcome.
```

The attempt records an interruption. This evidence alone cannot tell you which stage stopped. Look for **Stage reports** or the retained [pipeline artifacts](../pipeline.md#progress-and-reports).

### Inspect errors in the workspace

In [Studio](../studio.md), open **Runs** and choose the matching run. Compare **Report** with **Diagnostics** and **Logs**. Increase **Record limit** to see up to 500 records. These views use bounded reads. Continue in `ft tui` or inspect retained artifacts if the relevant evidence is missing.

In the Textual **Runs** workspace, open a run and select **Errors** beside
**Open JSON** above the inspection sections, or press **F4**. Press **Esc**
to return to the section you were viewing. The Errors button shows a count
when diagnostic coverage is complete. The view shows the run outcome
separately from recorded errors and warnings. Pipeline diagnostics are grouped by stage.
The stage list preserves pending and skipped states and links indexed child
runs in the same registry.

Use the severity and stage menus and the case-insensitive search to narrow
the loaded entries. Search covers the retained message and available archive,
instrument, job, task, and publication identifiers. **Details** shows the
complete retained message, with its available timestamp, attempt, JSON
pointer, or log line. Open the original JSON or log read-only in Neovim.
Protected content in the displayed text is marked as redacted.

**Load more evidence** continues through retained event records and artifact
references. **Previous** and **Next** move through loaded matches. The search
covers loaded evidence, including repeated occurrences. Counts describe
diagnostic entries, so a report and an event can each show the same message.
Unstructured Engine output appears under **Info / output** with its source;
its lines have no recorded severity.

The tab marks incomplete coverage when evidence remains unloaded or a
report, event, or indexed reference is missing, invalid, oversized, or
unavailable. Open **Coverage details** for the reason and use the original
artifact when available. A failed or interrupted run can have an outcome
without a retained diagnostic message. Engine capture limits and producer
redaction can also limit the evidence available to inspect.

The Errors view starts with errors and warnings. Choose **Info / output** or
**All diagnostics** to see retained Engine output alongside the failure
evidence. Diagnostic cards show the recorded failure, affected inputs when
available, and a next step. The original message and technical details
remain available.

For a Pipeline blocked during Conversion validation, the inspector can follow
the retained preparation reference when the report matches the selected
registry and the retained Pipeline recipe. It shows the Engine rejection,
the stages that completed, and a read-only link to the preparation report.
A missing report, unsafe reference, or fingerprint mismatch appears as an
evidence limitation. When the retained evidence does not establish a root
cause, the card says so.

### Investigate a blocked merge

For a pipeline, keep the parent ID and inspect the Merge stage and retained preparation report. For a **standalone** merge, find its blocked run first.

```bash registry
ft runs list --operation merge --status blocked
```

Use that standalone run ID to examine the diagnostics and inputs. Copy a candidate registry publication ID into `PUBLICATION_ID`.

```bash registry
ft runs report RUN_ID --section diagnostics
ft runs report RUN_ID --section inputs
ft datasets show --publication-id PUBLICATION_ID
```

When a preparation report says “Multiple verified submissions match,” compare candidate scope and evidence with the selected count. Follow the [merge selection and pinning walkthrough](../merge.md#when-multiple-verified-submissions-match) before editing the recipe. For an Engine failure, inspect Engine diagnostics and execution artifacts. For verified output with failed registration, use [registration recovery](#recover-incomplete-operations).

## Find the resulting dataset

Return to the pipeline ID. Use the **Merge registry publication** from the pipeline summary. If you closed the terminal, read the full retained report and look for `publication_id` in the entries under `stages.merge.result.publications`.

```bash registry
ft --json runs report RUN_ID
```

Use this registry ID for `PUBLICATION_ID` below. Choose a primary file from the publication for `FILE_ID`. Install [Arrow in the CLI environment](../../getting-started/installation.md#inspection-and-notebook-tools) before reading the schema.

```bash registry
ft datasets show --publication-id PUBLICATION_ID
ft datasets streams --publication-id PUBLICATION_ID
ft datasets schema FILE_ID
```

Check for Bybit BTCUSDT linear perpetual trades and L2 depth. A historical report can still refer to a retired publication. Check the [current catalogue and file fingerprints](datasets.md#verifying-datasets) before relying on its files.

### From a normalization run to its datasets

```bash registry
ft runs report RUN_ID --section outputs
```

For a standalone normalization run, use the registry publication ID from job results or indexed output resources. Get primary-file IDs from the report or publication inspection and use the same dataset commands above.

### From a merged publication to its source

```bash registry
ft datasets list --view publications --operation merge
ft datasets list --view files --publication-id PUBLICATION_ID
ft datasets lineage FILE_ID --publication
```

Lineage gives normalized parent file IDs and publication-level selections. Open a parent file to identify its normalization publication. To identify a standalone merge run, narrow the list by recipe, timing or retained execution paths and compare exact output IDs with the catalogue.

```bash registry
ft runs list --operation merge --limit 20
ft runs report RUN_ID --section outputs
```

For a pipeline, compare against the parent report instead. The CLI has no direct publication-to-run lookup, and old evidence may be incomplete.

### From a conversion run to its output

For standalone conversion, take the run ID from the list and the indexed output reference from the report. An indexed conversion uses its own work key in place of a registry publication ID.

```bash registry
ft runs list --operation convert
ft runs report RUN_ID
ft datasets show --output-ref OUTPUT_REF
```

Inspect per-job compatibility, verification and reuse evidence. See [Conversion inspection](../conversion.md#6-inspect-the-result).

## Understand attempts and reuse

A [pipeline resume](../pipeline.md#inspect-a-preparation-and-resume) can add an attempt under the original logical run. Use the attempt number and UUID to locate its evidence. Use the run ID for Runs commands. Indexed child runs have their own run IDs and can be opened independently.

A new request can reuse an earlier verified output. These fields come from `stages.merge.result` in the synthetic Binance pipeline report pictured above.

```json
{
  "execution": "complete",
  "verification": "verified",
  "registration": "registered",
  "disposition": "reused"
}
```

Here, `disposition` explains why all three outcomes can be successful without a new Merge execution. The retained report points to registry publication `3` and primary files `5`, `6` and `7` in that fixture. Follow the IDs in your own report instead of assuming the newest publication belongs to the newest request.

## Recover incomplete operations

| Last established fact | Next action |
| --- | --- |
| The pipeline stopped with retained evidence | Check the [resume requirements](../pipeline.md#inspect-a-preparation-and-resume) against the original workspace, registry and inputs. |
| A standalone job committed verified files but registration failed | Preserve the execution intent and follow [Normalization recovery](../../reference/cli/normalize.md#registration-and-recovery) or [Merge recovery](../../reference/cli/merge.md#registration-and-recovery). |
| An attempt retained its outcome but the run index still shows running | Preview [run index reconciliation](../../maintenance/publications.md#recover-run-index-metadata). This repairs history separately from publication registration. |

<a id="remove-old-runs-from-history"></a>

For cleanup, see [Remove retained runs](../../maintenance/publications.md#remove-retained-runs).
