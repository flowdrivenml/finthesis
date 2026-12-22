<a id="merge-registered-normalized-files"></a>

# Merge normalized data

Merge combines normalized trade and order book files into one timeline. Use it when your research needs several streams, instruments or exchanges in event order.

This guide merges the Bybit BTCUSDT trades dataset from the [normalization guide](normalization/index.md). One file is a small first run. Merging becomes useful when you add more streams.

See [three events in replay order](../concepts/ordering.md#chronological-and-causal-merge) for an example where a depth update must follow its initialization.

<a id="1-find-normalized-inputs"></a>

## Before you start

Start Studio with `ft studio`. It opens the production registry.

You need the saved normalization recipe `my_dataset` and its registered output. Check under **Datasets → Normalized**.

If you followed the [Quick Start](../getting-started/quickstart.md), you already have a merged result. Use the [parent pipeline report](inspection/runs.md#find-the-resulting-dataset) to find it.

<a id="start-from-a-normalization-recipe"></a>
<a id="select-file-dataset-ids-explicitly"></a>

## 1. Create a recipe from your normalization

1. Open **Workflows** and select **Merge**.
2. Select **New recipe**.
3. Select **From recipe**, choose `my_dataset` in the list, then **Replace draft from recipe**.
4. In **New recipe name**, enter `my_merge`.

The recipe takes the interval from `my_dataset`. FinThesis finds its registered files when you prepare. The new recipe starts with example file numbers, which **Replace draft from recipe** removes.

<a id="2-create-and-edit-the-recipe"></a>

## 2. Save the recipe

Select **Save recipe** and wait for **Saved**.

<a id="3-validate-the-recipe"></a>
<a id="selection-and-runtime"></a>
<a id="4-preview-preparation"></a>

## 3. Check the selected files

Leave **Dry run · Prepare only** unchecked and select **Prepare**. FinThesis resolves the files and checks the planned job with the Engine. It processes no data.

Look for the state **Prepared**. **Blocked** means a file is missing or ambiguous. See [troubleshooting](#troubleshooting).

<a id="5-run-the-merge"></a>

## 4. Run the merge

> [!WARNING]
> **Run** starts immediately, without asking you to confirm. **Dry run · Prepare only** does not affect it.

Select **Run**. The Engine writes the merged Parquet files and verifies them. FinThesis then registers them. Progress appears on the **Output** tab.

When an equivalent verified merge already exists, FinThesis returns it instead of processing again.

<a id="6-read-the-result-and-inspect-the-output"></a>

## 5. Inspect the result

When the state reads **Complete**, open **Datasets**. **Merged** is the default view. Select your BTCUSDT publication, then open **Preview**, **Schema** and **Integrity**.

## What next?

[Convert the merged data](conversion.md) into a target currency, or [inspect the dataset](inspection/datasets.md).

To see what happens if a required depth file is missing, [try a causal replay](explorer.md#inspect-merge).

## Merge more streams

Merge accepts trades and order book depth from several instruments and exchanges, if their layouts and instrument namespace are compatible.

1. Add the instruments to your normalization recipe, then [run it](normalization/index.md).
2. Create the merge from that recipe, as above.

To pick files yourself instead, select **Normalized inputs**. Choose files or publications, then **Replace with exact inputs** or **Use whole publications**.

<a id="supported-layouts"></a>
<a id="merge-tests"></a>
<a id="optional-recording-compatibility"></a>
<a id="timeline-ordering"></a>

## Supported inputs and ordering

Trades and depth can share one merge when their layouts and instrument namespace are compatible. Segmented depth requires causal ordering and all primary parts of each selected depth stream. See [merge Engine tests](../development/merge.md#testing-merge-changes) for fixture coverage. See [layout compatibility](../reference/data-formats/prepared-merge.md#merge-compatibility) and [recipe ordering](../reference/configuration/merge.md#timeline-ordering).

Merge combines compatible inputs in timeline order. It rejects unsupported overlaps and does not remove duplicate events in general. Rows keep their stream and source event provenance.

<a id="publication-and-recovery"></a>

## Troubleshooting

| Situation | First check |
| --- | --- |
| No eligible inputs | Confirm selection, interval, normalized input stage, and selected registry. |
| Input or provenance check fails | Read the specific preparation blocker and inspect the selected file or publication. |
| Rust validation unavailable | Check [managed Engine compatibility](../reference/configuration/merge-runtime.md#managed-engine-troubleshooting) and the retained runtime. |
| Engine fails | Inspect the retained execution result and Engine diagnostics. |
| Output committed but registration failed | Run `ft merge register PATH_TO_EXECUTION_INTENT --testing` with the retained `execution-intent.json`. |
| Interrupted | Inspect retained evidence for committed output before deciding between registration recovery and a new run. |

To recover registration in Studio, select **Runs**, open the run, and under **Recovery** select **Register**.

<a id="reading-the-merge-dashboard"></a>

### When multiple verified submissions match

In Studio, select **Normalized inputs**, choose the intended publication, then **Approve selected publications**. **Restore automatic discovery** clears the choice.

In the terminal, the preview can report matched files while selecting none. Inspect each candidate **registry publication ID**, then compare stream membership, source submission, integrity and interval with the normalization run you intend to use.

```bash
ft datasets show --publication-id PUBLICATION_ID
ft runs report NORMALIZATION_RUN_ID
```

In `ft merge edit my_merge`, add or replace `publication_ids = [101]` **inside the existing** `[selection]` table. Replace the illustrative ID with the intended trades publication. For multiple requested streams, list all publications needed from the intended generation. Keep only one `[selection]` table. Preview preparation again and check both the selected publication IDs and the selected file count. See [selection rules](../reference/configuration/merge.md#selection-and-ambiguity).

### Submit a prepared job separately

Use `ft merge prepare my_merge` when you need to inspect the exact job before execution. Check that the result is `prepared` with compatibility `validated`. Pass the reported JSON path to `ft merge run ./PATH_TO_MERGE_JOB.json`. Keep the job, preparation report, and pinned runtime together. See [prepared merge jobs](../reference/data-formats/prepared-merge.md).

For scripting, use global JSON and check the exit status together with the execution, verification and registration fields.

```bash
ft --json merge run my_merge > merge-result.json
```

When Forge can verify an equivalent completed merge, it returns the existing publication and skips processing. See [completed-work reuse](../reference/cli/merge.md#completed-work-reuse).

## Do it manually with TOML

Use this to script merges or keep the recipe under version control. The commands use the production registry. Add `--testing` to every `new`, `prepare`, `run`, `register`, `runs` and `datasets` command to use testing.

You need registered normalized files from the recipe `my_dataset`, and the merge Engine from the [standard installation](../getting-started/installation.md).

```bash
ft datasets list --operation normalize --status complete --view files
ft merge config validate
```

The second command checks the runtime TOML against the Engine. It does not check your inputs. Look for registered primary-file IDs in the dataset list or normalization result. A Parquet file on disk needs a complete normalized registry record, a committed manifest, and matching provenance to be selected. Use the registry file ID with `datasets show` to inspect its publication and stream membership. Registry publication IDs group files. They serve a different purpose from the file IDs used for inspection.

### Create the recipe

```bash
ft merge new my_merge --from-normalize my_dataset
```

This copies the source recipe's interval into a new managed merge recipe and saves a live reference to `my_dataset`. It searches the selected registry and reports candidate files and blockers. In a human terminal it also opens an editor. To revise the saved selection later, use:

```bash
ft merge edit first_merge
```

Later source edits can change which inputs match, while the merge interval remains as saved. The creation report reflects discovery before the editor opened. Run the preparation preview again after saving to review the current selection.

The saved recipe for this case has this shape. The interval is copied from `my_dataset`.

```toml
version = 1

[interval]
start = 2026-10-27T00:00:00Z
end = 2026-10-28T00:00:00Z

[selection]
source = "my_dataset"
```

See the [recipe reference](../reference/configuration/merge.md) for explicit file selections and every field.

### Validate and preview

```bash
ft merge validate my_merge
```

Validation checks TOML, recipe constraints and the local source reference. Registry eligibility and physical compatibility are checked during preparation.

```bash
ft merge prepare my_merge --dry-run
```

Check the selected files, their publications and stream ranks, the requested interval, ordering, and any missing requests or blockers. If the same normalization recipe has been run more than once, compare the candidate publications against the run you intended to merge. For segmented depth, make sure the selection includes every primary part needed to reconstruct the chosen stream. A `planned` result resolves the Forge selection and provenance. Paths shown in the plan are prospective. Rust job validation happens during persisted preparation. Fix selection blockers before running.

### Run

```bash
ft merge run my_merge
```

This prepares, validates, executes, verifies and registers in one command.

### Inspect the output

Check **Execution**, **Verification**, and **Registration** separately. A committed Engine publication can precede a registration failure. Use a registered output **file ID** from the result with `datasets show` or `datasets verify` in the same registry. The Engine job and publication identities are useful for retained evidence.

```bash
set -o pipefail
ft runs show RUN_ID
ft runs report RUN_ID
ft datasets show --publication-id PUBLICATION_ID
ft datasets show FILE_ID
ft datasets verify FILE_ID
```

Replace the uppercase placeholders with identities from your result or run history. The publication view shows its manifest and primary-file inventory. Each partition can contain several physical files. See the [identity table](../reference/cli/merge.md#identifiers). For causal output, read in timeline order and keep reconstruction context when replaying book state. See [merged publications](../reference/data-formats/publication-merge.md).

Continue with [dataset inspection](inspection/datasets.md), or use [conversion](conversion.md) for supported chronological or causal publications. See the [CLI reference](../reference/cli/merge.md) and [merge runtime settings](../reference/configuration/merge-runtime.md).
