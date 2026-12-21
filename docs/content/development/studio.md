# Studio architecture and verification

[FinThesis Studio](../workflows/studio.md) serves the built React application and local API from the installed Python environment. The browser requests operations from Forge. Rust processes the historical data. Existing project descriptors, SQLite identities, retained execution evidence and Parquet contracts remain authoritative.

Studio opens on **Home**. The **Research** group also contains **Notebooks**, **Projects**, **Templates** and **Environments**. Keep the active operation indicator available across pages. Historical reports live under **System → Run history** at `/runs`. A Python environment selects an interpreter. The Studio instance selects the testing or production registry independently.

## Follow a request

1. `ft studio` selects a checkout and registry environment. `forge/studio/server.py` owns the loopback socket. `session.py` exchanges a single-use two-minute URL fragment for an HTTP-only browser session on loopback. The page clears the fragment before posting it to the same origin.
2. The Vite application under `studio/src/` uses typed requests and TanStack Query. Keep registry, selection and project identities in the relevant query keys. Use decimal strings for nanosecond times, IDs and values that could lose precision as JavaScript numbers.
3. `forge/studio/datasets.py` reopens the selected inventory entry. A stream lookup checks membership before applying the half-open interval. A bounded preview limits the physical input separately from the returned rows.
4. `forge/studio/research.py` resolves the project and template, prepares a digest for review and checks the selection again on confirmation. The generated notebook reopens the inputs through `forge.lab.handoff`. Creating a notebook and starting its editor are separate operations.
5. `forge.lab.environments` resolves the interpreter from the notebook override or project assignment. `forge/studio/marimo_server.py` and `forge/studio/lab.py` manage the editor processes. Verify the selected Python executable inside the notebook as well as the server configuration.
6. The managed editor owns the live Python state. Reuse an existing matching session and stop only processes started by the relevant owner. Keep persistent credentials and private settings out of API responses and access logs.

## Native monitor lifecycle

[Studio monitor settings](../workflows/studio.md#watch-execution-in-a-terminal) belong to the local user and checkout, with independent choices for testing and production. Keep the preference separate from recipes, prepared jobs and execution fingerprints. The server accepts a fixed set of terminal choices.

1. The operation owner asks `forge/historical/engine/monitor.py` to start an observer. The CLI uses the current terminal. Python and Studio request a separate process through a supported desktop launcher.
2. Forge passes a private temporary directory to the relevant Engine execution. At each sample, Rust renders a bounded frame and atomically replaces the previous one. The observer reads the latest frame. Frame files are temporary display data. Verification and recovery use the usual reports and receipts.
3. Closing the external monitor leaves the operation running. Studio can reopen an active view for its own monitored operation. A held summary is local to the session. Use the controller to cancel work, then inspect the retained outcome.

<a id="supported-actions"></a>

## Workspace parity

A Studio operation uses the same service as its CLI or [Python](../python/index.md) equivalent. The controller owns writes and progress. Server-side checks constrain file selection, registry identity and cancellation. Use disposable fixtures to verify the following boundaries.

| Capability | Studio controls | Regression case |
| --- | --- | --- |
| Navigation and registry | Home, recent notebooks, project selector, command search and registry indicator | Compare two registries with overlapping numeric IDs. Reopen the original instance. |
| Notebooks | Search by project, editor and interpreter, rename, duplicate, move, delete | Change a file after review. Reject a stale edit. Preserve project-bound inputs when refusing a move. |
| Templates | Gallery, editable drafts, save from notebook, review and publication | Compare native Python and IPYNB sources. Check that import executes no cells and that later edits leave existing notebooks intact. |
| Environments | Create, assign, change packages, export and restore | Check `sys.executable` and imports inside both editors. Reject changes to the application runtime. |
| Providers and catalogue | Markets, scope status, synchronization, refresh, instrument and specification declarations | Inspect cached data offline. Fail one provider and retry only its scope. Reject a conflicting historical specification. |
| Ranking | Policy validation, build, update, snapshot history and deletion review | Verify eligibility again after changing a dependency. |
| Recipe lifecycle | Managed editor, duplication, archive, restoration, validation and Python export | Reject a stale save. Compare generated Python and the original validated recipe. |
| Acquisition | Select instruments and streams, plan, map and download | Check separate venue identities and retained raw revisions. |
| External data | Import and registration, source inspection and sample review | Restrict custom directories with `FINTHESIS_RECORDING_ROOTS`. Change one source after planning. |
| Normalization | Profile sample, draft, validation, installation, registration, preparation and batch execution | Check exact archive identities and [specification evidence](metadata-resolution.md). Distinguish preparation failure from an unregistered committed output. |
| Merge | Direct file selection or derived inputs, prepare, run and recover | Select primary files across pages. Check publication identity and retained order. |
| Conversion | Target, reference streams, upstream recipe or merged publication | Inspect the resulting output reference and original publication separately. |
| Pipelines | Plan, run, stop after preparation, status, report and resume | Check stage progress and diagnostics in the parent report. |
| Datasets | Raw, normalized, merged and converted inventory, preview, schema, streams, coverage, partitions and lineage | Read exact nanoseconds. Compare recorded metadata to current physical verification. |
| Storage | Integrity, registration migration, summary refresh, saved cleanup and reconciliation | Change a target after preview. Reject stale deletion and check the receipt of an approved action. |
| Run history | Owned operations, indexed history, unindexed evidence, indexing and reconciliation | Cancel owned work. Escalate only the active operation. Retain unrelated processes and reports. |
| Projects | Initial notebook, project environment, dataset handoff and workflow reproduction | Check UUIDs after [migration](../research/migration.md). Try a duplicate destination, an expired preview and reopening both formats without running a job. |
| Evidence | Snapshots, studies, trials and registered result comparison | Check project scope and distinguish missing evidence from empty results. |
| Replay | Projects → Templates and local replay | Submit a versioned local workload. Compare the receipt with the CLI. |
| Native monitor | Default preference, per-run override, hold and reopen | Detach during a job, reopen and check that only one computation ran. Compare a missing-terminal warning with the actual retained outcome. |
| Settings and Engine | Configuration drafts, runtime inspection, inventory, managed builds and diagnostics | Reject stale edits and verify checksums after a build. |
| Registry | Identity, migrations, backup and guarded restore | Restore only into a new disposable database. Check UUID and migration history. |

## Verify a change

From the checkout, use the [development setup](setup.md) and run the frontend checks with the pinned Node version.

```bash
cd studio
npm ci
npm run verify
```

From the repository root, run the focused integration tests with Studio dependencies. Check selected counts and skipped tests.

```bash
uv run --project forge --locked --group dev --group studio pytest -c forge/pyproject.toml \
  forge/tests/integration/test_studio*.py \
  forge/tests/integration/cli/test_studio*.py \
  forge/tests/integration/cli/test_notebook_editors.py
```

After installing the managed normalize and merge binaries, exercise the [Quick Start](../getting-started/quickstart.md) in disposable registries. The tests use local HTTP responses and real Engine binaries. They cover offline and resumed execution without contacting Bybit.

```bash
FINTHESIS_TEST_PIPELINE=1 uv run --project forge --locked --group dev --group studio \
  pytest -c forge/pyproject.toml forge/tests/integration/cli/test_historical_prerequisites.py
```

Follow the [Studio client checks](https://github.com/flowdrivenml/finthesis/blob/main/studio/README.md) to regenerate the OpenAPI types and run `npm run test:browser`. The browser test requires both managed editors and the installed FinThesis Research kernel. It exercises opening a notebook without evaluating cells. Run `ft studio doctor --smoke-test` separately to execute disposable probes.

For installed checks, use a disposable checkout and an existing test publication in its testing registry. Start `ft studio --testing`, create a project, [review a stream and interval](../workflows/studio.md#select-one-interval), then open the notebook. Inspect the preview and notebook output in both themes. Reopen the selection, change a bound and compare the results. Stop the managed editor and check that a separately launched server remains available.
