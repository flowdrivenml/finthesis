# FinThesis Studio

Open a registered dataset, isolate one stream and carry the selected interval into a Python notebook. The browser connects to Forge on your computer. SQLite holds the registry, Parquet holds the events and FinThesis Research provides two local editors. Choose **marimo** for new interactive notebooks or **JupyterLab** for existing `.ipynb` workflows.

## Start and reopen Studio

The [standard installer](../getting-started/installation.md) opens Studio on an interactive desktop. To start or reopen it yourself, run

```bash
ft studio
```

Keep the terminal open. Check the environment in the header and the registry UUID in **Diagnostics** against `ft database status`. If you deliberately prepared data in testing, use `ft studio --testing` and `ft database status --testing` instead. Numbers such as publication ID 3 can mean different things in those two registries.

Studio opens your default browser on a free `127.0.0.1` port. If you close the tab, rerun the same command. The new tab connects to the running instance for that checkout, registry and settings. If the browser stays closed, use `ft studio --no-browser` and open the one-use link on this computer within two minutes. Stop the original instance before changing the registry file, settings or [port](../reference/cli/forge.md#browser-workspace).

## Manage the Studio lifecycle

```bash
ft studio status
ft studio stop
ft studio stop --notebooks
ft studio stop --all
ft studio restart
ft studio restart --testing --no-browser
```

`ft studio status` reports the state (running, stopped, suspended or unresponsive), environment, PID, address, uptime, managed notebook servers and migration-blocking locks. `ft studio stop` gracefully terminates the selected instance; `--notebooks` also stops managed notebook servers for that environment, and `--all` covers both environments. Only verified FinThesis processes are signalled — unrelated JupyterLab or Marimo servers are left alone. Add `--force` only for verified processes that ignore graceful shutdown. `ft studio restart` stops the instance, waits for its locks and port to be released, and relaunches it. Add `--json` before the subcommand (for example `ft --json studio status`) for machine-readable reports.

In **Diagnostics**, check the environment before opening the other registry in a new tab. Your current operations stay with their original registry. An additional server started from Studio shares the lifetime of the launching process.

> [!IMPORTANT]
> Keep sign-in links and browser sessions private. Never forward the listener or include links or cookies in issue reports. A kernel runs code with your account’s privileges. Inspect unfamiliar notebook sources before you run them.

## Start a research project

On **Home**, reopen a recent notebook or choose **New project**. Pick a name such as `liquidity`, describe your question and select a [Python environment](../research/environments.md). Choose **Create isolated environment** to install an independent set of research packages with uv.

![FinThesis Studio Home showing recent notebooks, projects, dataset availability and Python environments](../assets/screens/studio-home.webp)

*A local project is ready for analysis. You can start writing a notebook before acquiring market data.*

Use **Include an initial notebook** to pick an editor and [template](../research/templates.md). For an existing dataset, select its stage, publication or output, stream and time window. Create the project and review the exact binding before opening the notebook. If review fails, the project remains available. Select **View project** to continue there.

![New project form with an environment, marimo notebook and template](../assets/screens/studio-creator.webp)

Projects live directly under `research/`. Check the [upgrade procedure](../research/migration.md) if you already have local projects. The shared `templates/` folder holds notebook and project templates.

In **Notebooks**, search across projects or filter by editor and Python environment. Open the notebook controls to duplicate, rename, assign an interpreter or save a template. A project-bound notebook must keep its project identity. To reuse its logic elsewhere, publish a template and review fresh data bindings. For a compatible move, choose the destination and a free name. Save and stop active editors before renaming, moving or deleting files. Deletion requires the exact filename.

## Reproduce a workflow

In **Markets**, load missing metadata for the exchange and market you need. Browse existing local data independently of synchronization. In **Workflows**, add instruments and streams to the selection, review the interval and save your recipe. Validate it and review the plan before starting work. Keep the parent run ID for [status and recovery](inspection/runs.md).

Choose **View Python** on a saved recipe to inspect the [Python workflow](../python/index.md), copy code or create a notebook for a research project. Review the plan in the notebook before requesting execution. To study an existing publication without processing it again, follow the selection steps below. To reuse a notebook as a project template, start with a standalone notebook. A notebook tied to a reviewed selection belongs to its original research project.

In a saved import or registration recipe, choose **Edit recording selection**. Select up to 32 files per change. Compare **Preview additions** and **Preview replacement** before using **Save reviewed selection**. Saving changes the recipe only. For external files, approve the source directory with `FINTHESIS_RECORDING_ROOTS` before launching Studio. Use `FINTHESIS_DATA_ROOTS` for approved storage destinations. See [application configuration](../reference/configuration/application.md#edit-from-studio).

## Choose a publication

- **First visit** — Prepare historical data in **Workflows**, [register existing recordings](acquisition/external-data.md) or open a project without data.
- **After the Bybit run** — Open **Datasets → Merged**. Match the registry publication ID from the [Quick Start](../getting-started/quickstart.md) and select the Bybit BTCUSDT trade stream. If the publication is missing, [inspect the parent run](inspection/runs.md) before repeating the download.

A merged file can contain multiple instruments and event kinds. Check the exchange, market, instrument and stream before filtering. The primary file ID identifies a particular file. A converted output has its own output reference. Raw archives need normalization before research selection.

Use **Filters** to narrow the inventory. Filters apply to the current page. Use the next page if there are no matches. Inside a publication, **Streams** lists individual members, **Lineage** shows retained input references and **Partitions** describes physical organization. Changing an inventory filter leaves the preview bounds independent.

## Select one interval

Open **Streams** and choose **Select stream** beside the Bybit BTCUSDT trades. In **Time coverage**, choose **Event** (`event_timestamp_ns`). Enter UTC times or integer nanoseconds. The start is included and the end is excluded. These bounds select the first two requested days of the Quick Start.

| Bound | UTC | Unix nanoseconds |
| --- | --- | ---: |
| Start, included | `2026-10-27 00:00:00Z` | `1793059200000000000` |
| End, excluded | `2026-10-29 00:00:00Z` | `1793232000000000000` |

Choose **Apply to selection** and verify the applied bounds. Open **Preview**. Compare the raw timestamps to your question. The first and last observed events alone cannot rule out internal gaps.

![Dataset inspection with Bybit historical metadata and publication evidence](../assets/screens/studio-dataset.webp)

*This test registry uses local provider responses to exercise the Bybit pipeline. Check the retained specification source for your publication.*

For all three days, use the requested window from `2026-10-27 00:00:00Z` up to `2026-10-30 00:00:00Z`. Use [system time](../concepts/time.mdx) only when the question concerns that clock. A bounded preview reads a physical prefix and returns up to 50 matches. An empty preview can mean the first matching event falls later in the file. Neither the preview nor the observed endpoints prove uninterrupted coverage.

## Create and open a notebook

1. Choose **Use in Research**. Keep just the selected stream for this example. For a comparison you can **Include additional streams** under the same clock and interval. Select a project or create `liquidity`. Creating a project writes its descriptor immediately under `research/`.
2. Keep **marimo** as the notebook environment and choose the `exploration` template. To create a Jupyter notebook instead, select **JupyterLab** and its `exploration` template. Enter `trade_flow` as a new notebook name without the extension. Review any template parameters and choose **Review selection**.
3. Check the project, registry, stream, clock, bounds, ordered files, editor, runtime and destination. The preview creates no notebook. If an input changes, return to the selection and preview again.
4. Choose **Create & open in marimo** or **Create & open in JupyterLab**. To defer the editor launch, use **Create notebook** instead. Confirmation rechecks the reviewed inputs and writes the notebook exclusively. Existing files are preserved.
5. Read the setup cell before running it. Creation and opening execute no cells. In [marimo](../research/marimo.md), run the setup and the bounded preview. In JupyterLab, choose **FinThesis Research**, press Shift+Enter to run setup and try this in a fresh cell for the single-file example.

```python
((rows,),) = research_inputs
print(rows.request)
print(rows.head(3))
```

Compare the event time with your preview. The notebook refers to the reviewed inputs, so it still needs the original files and registry. See [reopen a reviewed selection](../research/reviewed-selection.md) to check the scope after a kernel restart and [JupyterLab tools](../research/notebooks.md#work-in-finthesis-research) for completion, formatting and debugging.

When you use a custom Jupyter template in Studio, choose a Python notebook. Studio sets the FinThesis Research kernel in the new copy before review. The original template stays unchanged.

## Load one market

Open **Markets → Update market**. Select Bybit and linear, choose **Load missing metadata** and check **Review request** before **Confirm provider request**. You can browse local datasets while synchronization runs. A provider failure can leave other scopes usable. Check the affected scope before retrying.

For Bybit-only statistics choose **Refresh observations** for that scope. To publish from retained observations, open **Policies → turnover → Build snapshot**. Inspect the snapshot coverage separately from historical archive availability. See [market discovery](markets/index.md).

## Review a workflow

**Review the Bybit recipe** on Home opens the pipeline recipe. Check `bybit_quickstart` in **Workflows**. Use **Validate** first. Review the action, registry and recipe digest, then confirm. Planning and validation can finish without creating an indexed run. The optional conversion preview leaves the saved recipe unchanged.

Use at most six fractional digits for recipe datetime boundaries. Fields named `start_ns` or `end_ns` accept integer nanoseconds. Dataset selections retain nanosecond precision.

Select **Run** and check the download and storage implications before confirming. To inspect prepared inputs before Engine execution, use the stop-after-preparation option. Open **Background activity** in the header to follow or cancel an operation. Select **System → Run history** to investigate reports. After a cancellation, wait for cleanup to finish. A retained run marked running cannot establish that an external process is still alive.

If a stage fails, inspect the report and diagnostics before retrying. A pipeline stage can retain Engine evidence without a separate child run. For registration recovery, check the exact execution intent and original registry. See [Inspect a run](inspection/runs.md) for the corresponding CLI commands.

For local inputs, [bind recordings](acquisition/external-data.md#bind-local-recordings-in-studio) before planning an import or registration. For later analysis, [inspect project studies, local snapshots and registered results](../research/studies.md#inspect-history-in-studio).

## Watch execution in a terminal

In **Configuration → Application → Native execution monitor**, choose whether to **Open by default** for supported runs. The default is off. Select **System default**, **Ghostty** or **Konsole** as the preferred terminal. To leave the final summary visible, enable **Keep terminal open after completion**. Studio saves these settings for the current checkout and registry choice.

When reviewing normalization, merge, conversion or a pipeline, set **Open native execution monitor** for that run. A separate terminal follows the computation. If the desktop has no supported terminal, follow progress in **Background activity**. Check the operation before retrying.

![Studio run review showing the native monitor override, selected terminal and hold preference](../assets/screens/studio-monitor.png)

Press `q` or Ctrl+C in the monitor window to detach. To return to an active monitored operation, choose **Open monitor**. To cancel the work itself, use Studio. See [monitor controls and outcomes](../reference/cli/engine.md#detach-or-cancel) for the differences between terminal, Python and browser sessions.

## Inspect local settings and storage

**Diagnostics** shows the environment and managed Engine status. In **Configuration**, compare an effective value with its source. Select an editable field, review the proposed change and apply it. Reset is available for eligible explicit settings and can restore an inherited pipeline value. If the file changed during review, refresh and check the new values before trying again.

Use [Configuration Explorer](../reference/configuration/explorer.md) to review linked changes to settings in one managed file. Restart Studio to use new application settings. Saved Engine settings apply to subsequent operations. Editor commands and custom settings files stay read-only. To offer alternative data directories, set `FINTHESIS_DATA_ROOTS` to a colon-separated list of existing absolute directories before starting Studio.

For pending Testing migrations, open **Diagnostics → SQLite registry → Review migration**. Verify the selected identity, confirm and restart Studio. Use **Storage → Review backup** before modifying the Testing registry. To rehearse restoration, open **Diagnostics → Restore a Testing backup** and enter the backup ID relative to `data/backups/`. Review the target and type the new disposable database name before confirming. The restore leaves the source registry in place.

To rebuild an Engine, open **Diagnostics → Build a managed Engine**. Review the target, job count and offline choice before confirming. Follow progress or request cancellation under **Run history**.

Open **Storage** to inspect raw archives and their recorded sizes. Check the selected registry and exact local copy before confirming verification or reconciliation. Both can change recorded status. Pruning or deleting a copy removes local bytes. Review its identity and the proposed action before confirming. See [storage maintenance](storage.md) for cleanup plans and [testing backups](../maintenance/database.md) for the limits of a registry copy.

## Save, stop and resume

Use **Notebooks → All projects** to search by notebook name, project or editor. Choose a match to inspect its project. Opening the editor is a separate action.

Save your work in the editor. Closing a tab leaves the server running. In **Notebooks**, select the same project and open the existing notebook. Studio tracks individual marimo notebooks and a JupyterLab server for the project. If the browser blocks the editor tab, follow the return link for that session. The editor retains its own authentication and runs on a separate local port.

To end a session, save all notebooks and confirm **Stop marimo** for the active notebook or **Stop Lab** for the selected project. Kernel variables disappear. Files remain on disk. Wait for any processing to finish before pressing Ctrl+C in the Studio terminal. This stops Studio and its managed sessions. A separately launched `ft research open liquidity` has its own terminal and lifetime.

## Diagnose and repair

![Studio Diagnostics in an isolated Testing workspace showing the Engine binaries, marimo, JupyterLab and the managed Python tools](../assets/screens/studio-diagnostics.webp)

*Open Diagnostics to check the registry and installed components. A ready kernel entry confirms configuration. The smoke test below starts the kernel and runs a disposable notebook.*

```bash
ft studio doctor
```

Compare the profile, interpreter, registry and kernel with the installation you intended. Add `--testing` after `doctor` to check testing. The normal check runs no notebook. To verify the managed kernel explicitly, run

```bash
ft studio doctor --smoke-test
```

This runs a disposable marimo calculation and a separate Jupyter kernel check for the installed interpreter and imports. It leaves project notebooks untouched. Check editor interactions separately in each browser session.

| Symptom | Next action |
| --- | --- |
| Missing browser bundle, kernel or tooling | Stop managed sessions. Rerun `./install.sh` in the intended checkout, or `./install.sh --dev` for the development profile. A minimal installation omits these tools. |
| Registry unavailable | Check [database status and identity](../getting-started/installation.md#inspect-a-database) before applying migrations. Avoid creating a second registry to work around an old filename. |
| Browser stays closed or sign-in fails | Run `ft studio --no-browser` with the same environment and open the fresh link locally within two minutes. Omit `--port` if the port is busy. |
| Notebook saved but the editor failed | Keep the saved notebook. Check the diagnostics, then use **Open existing notebook** or open it from **Notebooks**. |
| Setup cell rejects a selection | Check the registry UUID, data root, membership and files. [Review the selection again](../research/reviewed-selection.md) and choose a fresh name if the intended inputs changed. |

See [Studio architecture](../development/studio.md) for the application boundaries and the [CLI index](../reference/cli/index.md) for automation.
