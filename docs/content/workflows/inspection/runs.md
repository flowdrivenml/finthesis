<a id="inspect-execution-history"></a>

# Inspect a run

Find the [Bybit Quick Start](../../getting-started/quickstart.md) in Forge history, check which stages finished and follow the merged output to its Parquet files. For an interrupted run, start with the last recorded stage before you decide whether to resume.

[Compare registration failure and interrupted registration](../explorer.md#inspect-publication) before choosing a recovery action.

<a id="find-the-run-and-read-its-lifecycle"></a>

## Find a run

Use **Default** for the Quick Start. The selector resets to **Default** on each page. For a testing run, select **Testing** again on each page to add `--testing` to its inspection commands. The two [SQLite registries](../../getting-started/installation.md#select-a-sqlite-registry) have separate histories. The same numeric publication or file ID can identify different objects in each.

```bash registry
ft runs list --operation pipeline --recipe bybit_quickstart --limit 5
```

Match the start time and recipe to your invocation. Copy the full **Run ID**, including the `pipeline-` prefix, into each `RUN_ID` placeholder. Duration appears when both timestamps are recorded.

In [Studio](../studio.md#review-a-workflow), use **Run history** to inspect indexed history. A Studio operation ID refers to work owned by the current server. Use the persisted **Run ID** for later CLI inspection when one is available. Review **Report**, **Diagnostics** and **Logs** separately. If a bounded view omits evidence, inspect the retained source in the execution directory.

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

In [Studio](../studio.md), open **Run history** and choose the matching run. Compare **Report** with **Diagnostics** and **Logs**. Increase **Record limit** to see up to 500 records. These views use bounded reads. Inspect retained artifacts if the relevant evidence is missing.

Compare each diagnostic with the recorded attempt, stage and input references. The same message can occur in an event and a report. Some Engine output lacks structured severity. Missing, invalid or oversized evidence limits the conclusion you can draw. A failed run can have an outcome without a retained diagnostic message.

For a pipeline blocked during Conversion validation, compare the pinned recipe and registry with the retained preparation report before acting on the Engine rejection. If the fingerprints differ or the report is unavailable, the evidence is insufficient to identify the cause.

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

## Locate a registration delay

Start with the execution report and the registration directory it names. A committed publication, a committed SQLite transaction and a saved receipt are three distinct events.

- `registration-intent.json` records the proposed registration. An older interrupted report can say `not_started` even when this file exists.
- `registration_phase` identifies the checkpoint. Current reports separate registry lookup, metadata preparation, SQLite writer acquisition, publication and file inserts, lineage, commit and receipt persistence. During a write, progress remains at the writer checkpoint until the transaction closes.
- `registration_timings_ms` records elapsed milliseconds. The parent report can include the final receipt write once it returns. A suspended process or delayed worker can extend elapsed time. The timings alone cannot identify the cause.
- `registration-result.json` records the outcome. If `transaction` is `uncertain` or the receipt is missing, keep the original registry and intent. Recovery checks existing publication and file identities before inserting missing records. A successful commit can survive a lost receipt.

For conversion, check `indexing` and the output reference. The conversion job report records index and receipt durations separately from Engine processing.

## Recover incomplete operations

| Last established fact | Next action |
| --- | --- |
| The pipeline stopped with retained evidence | Check the [resume requirements](../pipeline.md#inspect-a-preparation-and-resume) against the original workspace, registry and inputs. |
| A standalone job committed verified files but registration failed | Preserve the execution intent and follow [Normalization recovery](../../reference/cli/normalize.md#registration-and-recovery) or [Merge recovery](../../reference/cli/merge.md#registration-and-recovery). |
| An attempt retained its outcome but the run index still shows running | Preview [run index reconciliation](../../maintenance/publications.md#recover-run-index-metadata). This repairs history separately from publication registration. |

<a id="remove-old-runs-from-history"></a>

For cleanup, see [Remove retained runs](../../maintenance/publications.md#remove-retained-runs).
