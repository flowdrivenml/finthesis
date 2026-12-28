# FinThesis Studio

Studio is the browser app for FinThesis. Use it to prepare data, inspect datasets and start research notebooks on your own computer.

This guide takes a merged dataset from the [Quick Start](../getting-started/quickstart.md) into a notebook.

## Before you start

You need the [standard installation](../getting-started/installation.md) and a registered dataset. Without one, you can still start a [research project](#start-a-research-project).

## Start and reopen Studio

The installer opens Studio on an interactive desktop. To start or reopen it yourself, run

```bash
ft studio
```

Keep the terminal open. Check the environment in the header and the registry UUID in **Diagnostics** against `ft database status`. If you deliberately prepared data in testing, use `ft studio --testing` and `ft database status --testing` instead. Numbers such as publication ID 3 can mean different things in those two registries.

Studio opens your default browser on a free `127.0.0.1` port. If you close the tab, rerun the same command. The new tab connects to the running instance for that checkout, registry and settings. If the browser stays closed, use `ft studio --no-browser` and open the one-use link on this computer within two minutes. Stop the original instance before changing the registry file, settings or [port](../reference/cli/forge.md#browser-workspace).

## Choose a publication

- **First visit.** Prepare historical data in **Workflows**, [register existing recordings](acquisition/external-data.md) or open a project without data.
- **After the Bybit run.** Open **Datasets → Merged**. Match the registry publication ID from the [Quick Start](../getting-started/quickstart.md) and select the Bybit BTCUSDT trade stream. If the publication is missing, [inspect the parent run](inspection/runs.md) before repeating the download.

A merged file can contain multiple instruments and event kinds. Check the exchange, market, instrument and stream before filtering. The primary file ID identifies a particular file. A converted output has its own output reference. Raw archives need normalization before research selection.

Use **Search** or **Filters** to narrow the list, and **Inspect** to open a dataset. The **Streams** table lists its members. **Lineage** shows the retained inputs and **Partitions** shows how the files are organized.

## Select one interval

1. Under **Selected stream**, choose the Bybit BTCUSDT trades.
2. Select **Set time range**.
3. Set **Clock** to **Event timestamp**.
4. Enter the start and end below, then select **Apply to selection**.

| Bound | UTC | Unix nanoseconds |
| --- | --- | ---: |
| Start, included | `2026-10-27 00:00:00Z` | `1793059200000000000` |
| End, excluded | `2026-10-29 00:00:00Z` | `1793232000000000000` |

These bounds select the first two days of the Quick Start. For all three, end at `2026-10-30 00:00:00Z`.

Open **Preview** and compare the raw timestamps with your question. A preview reads the beginning of the files and returns up to 50 matches, so it can be empty when the first match is later. Neither the preview nor the first and last events prove uninterrupted coverage. Use [system time](../concepts/time.mdx) only when your question concerns that clock.

![Dataset inspection with Bybit historical metadata and publication evidence](../assets/screens/studio-dataset.webp)

## Create and open a notebook

1. Select **Use in Research**. Keep just the selected stream for this example. For a comparison you can **Include additional streams** under the same clock and interval. Select a project or create `liquidity`. Creating a project writes its descriptor immediately under `research/`.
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

## What next?

Read [working with reviewed data](../research/reviewed-selection.md), or compare experiments with [studies](../research/studies.md).

## Find your tools

The sidebar holds the everyday pages. Other pages, such as **MLflow**, **Optuna**, **Storage**, **Diagnostics** and **Run history**, open with Ctrl+K, or you can pin them. Where this guide names one of those pages, open it that way.

**Edit sidebar** lets you drag tools between sections or move them with the arrow buttons, add, rename and remove sections, and unpin. **Layouts and pages** pins any Studio page or project, and offers the **Minimal**, **Quant research**, **Machine learning** and **Development** layouts. It asks before replacing a layout you arranged yourself. **Reset** returns to the default and **Done** finishes. Unpinning only hides a tool. Nothing is uninstalled, stopped or deleted, and its address keeps working.

**Pin** on a project, notebook, dataset, saved recipe or study keeps it in the sidebar under **Pinned**. Datasets, recipes and studies appear only in the registry where you pinned them. If an item no longer exists, Studio marks it **not found** so you can unpin it. The sidebar and pins are stored privately on this computer and are the same in Production and Testing.

Press Ctrl+K to search. Pinned and recent work comes first, then pages, apps, actions such as **New notebook** and **Edit sidebar**, and your notebooks and projects. It only takes you to a page. Anything that writes data or runs a job is still reviewed there.

## Apps

**Apps** at the bottom of the sidebar shows tools for writing trading systems. It works on Linux.

![The Apps page with suggestions for a project, apps on this computer and tools by goal](../assets/screens/studio-apps.webp)

- **On your computer** lists the recommended tools Studio found, and other developer and science apps. It reads desktop files, the commands on your `PATH` and Python packages, without starting anything. **Check again** looks once more.
- **Browse by goal** shows recommended tools with one button each: **Open**, **Install**, **Add to project** or **Website**. Each is marked **Open source**, **Free to use** or **Needs an account**.
- **Suggested for** your project shows at most three tools that fit what it contains, with the reason, for example that it uses PyTorch or has Rust code. The rules run on your computer. **Hide** removes a suggestion for good.

The menu on an app pins it to the sidebar, adds it to an environment, shows what Studio sets when opening it, and links to its website.

### Add a tool to an environment

Tools that are Python packages, such as DuckDB, MLflow, py-spy or VisiData, can go into any managed environment. Choose **Add to an environment…** on the tool, pick the environment and check the command. With a project open, a command-line tool in its environment can then be opened there.

### Open an app

One click opens an app. With a project chosen, editors and terminals open in its folder with the project's Python on `PATH` and the MLflow address set. Without one, the app opens on its own. **What Studio sets** shows the program, folder and variables.

An app that is already running may reuse its window and ignore the variables, a Flatpak app may not see your programs, and a shell startup file can change `PATH` again. Studio writes no editor settings. Closing Studio leaves the app open. Studio does not hold the environment while the app runs, so avoid rebuilding its packages at the same time. If Studio runs without a desktop, for example over SSH, apps cannot be opened and the page says why.

### Install a tool

**Install** and **Add to project** first show the exact command and where it installs. Nothing runs until you confirm. Studio never uses `sudo`.

| Kind | What happens |
| --- | --- |
| Desktop app | `flatpak install --user` from Flathub. Flatpak and the Flathub remote must already be set up. |
| Terminal tool in Python | `uv tool install`. |
| Project package | The project's environment changes the same way as on **Environments**. **Standard research** is protected, so Studio offers to create an environment for the project. |
| Distribution package | Studio shows the command for Ubuntu, Debian, Fedora or Arch. Copy it, run it, then choose **Check again**. |

One install runs at a time. You can cancel it and read its log. Studio checks that the tool is there before offering **Open**.

### Search Flathub

**Search Flathub** finds more developer and science apps with a stated license, and marks those that are not open source. Your search text is sent to flathub.org only when you search. Results are kept for a day. Studio may also download an app's icon from Flathub.

### Tradoor Terminal

[Tradoor](https://github.com/tradoor-terminal/tradoor) is a separate AGPL-3.0 program for crypto charts and order flow. Choose **Trading** under Browse by goal. Studio builds it on your computer and runs it with Docker. It opens in its own tab and is never embedded in Studio.

> [!WARNING]
> Tradoor can place real orders if you connect an exchange. FinThesis does not check or control those orders. It adds its own partner code to Bitget and Gate orders. Follow Tradoor's advice on keys: use a dedicated key on a sub-account with withdrawals turned off.

**Needs:** Docker with Compose v2 on an x86_64 computer, permission to use Docker, and enough free space for a from-source build (Studio asks for 12 GB). The first build can take a long time. Studio never uses `sudo`, installs Docker or changes your groups. **Use the website instead** opens <https://tradoorterminal.com> and needs none of this.

**What runs:** PostgreSQL, the Tradoor server and its recorder, in the Compose project `finthesis-tradoor`. Only the web server is published, on `127.0.0.1`. Studio opens it as `http://localhost:<port>`, so your browser does not send it Studio's sign-in cookie. The port is chosen once and kept, because the browser ties layouts and trading keys to the address. Footprint history downloads are off.

**Privacy:** Studio never reads exchange keys. Your browser keeps them. Tradoor connects to exchanges for market data. When you view the card, Studio asks GitHub's public API for Tradoor's newest release, at most every six hours. The login password is made for you; use **Copy login password** once in each browser. It and the database password are kept in `~/.local/share/finthesis/apps/tradoor` (under `$XDG_DATA_HOME` if set), readable only by you.

**Running:** It keeps running when Studio closes and does not start after a reboot. Turn on **Stop when Studio closes** in its menu to change the first.

**Updating:** **Update to vX** builds that release's exact commit, backs up the database to the `backups` folder above, then switches. If the new version does not start, Studio restores the old version and the backup. A release marked *Not reviewed by FinThesis* is Tradoor's code that nobody here has checked, including the page that signs orders. The backup covers the database, not the recorded candle files.

**Disk use and removal:** Programs are Docker images, data is in two Docker volumes, and build layers stay in Docker's build cache. **Remove** deletes the containers and images and keeps your data. Tick **Also delete its data** to delete volumes, passwords and backups too. Studio leaves the build cache alone; `docker builder prune` clears it for every project on the computer. Remove exchange keys in Tradoor or your browser before removing the app, and disable them at the exchange.

## Start a research project

On **Home**, reopen a recent notebook or choose **New project**. Pick a name such as `liquidity`, describe your question and select a [Python environment](../research/environments.md). Choose **Create isolated environment** to install an independent set of research packages with uv.

![FinThesis Studio Home showing recent notebooks, projects, dataset availability and Python environments](../assets/screens/studio-home.webp)

*A local project is ready for analysis. You can start writing a notebook before acquiring market data.*

Use **Include an initial notebook** to pick an editor and [template](../research/templates.md). For an existing dataset, select its stage, publication or output, stream and time window. Create the project and review the exact binding before opening the notebook. If review fails, the project remains available. Select **View project** to continue there.

![New project form with an environment, marimo notebook and template](../assets/screens/studio-creator.webp)

Projects live directly under `research/`. Check the [upgrade procedure](../research/migration.md) if you already have local projects. The shared `templates/` folder holds notebook and project templates.

**Notebooks** shows every notebook as a card, newest first. Search by name or project, or filter by project, editor and Python environment. Select a card to see its details and choose **Open notebook**, or double-click the card. **Duplicate** copies it. **Edit** renames, moves or deletes it, assigns an interpreter, saves a template and picks its cover. A project-bound notebook must keep its project identity. To reuse its logic elsewhere, publish a template and review fresh data bindings. For a compatible move, choose the destination and a free name. Save and stop active editors before renaming, moving or deleting files. Deletion requires the exact filename.

Covers are illustrations chosen from the notebook's name. They are not results. Choosing another cover leaves the notebook file unchanged.

### Projects, templates and the Scratchpad

**Projects** previews one project and lists the others. Open a project for its research path (notebooks in filename order), recently edited files, environment and settings. **New project** starts blank or from a template. Project names have no spaces, so Studio shows the name it will create when you type one with spaces. **Templates → Whole projects** lists Market microstructure, Basis and carry, Execution cost and any project templates saved in this workspace. Each built-in notebook waits for data and states what it needs.

Use the **Scratchpad** at the bottom of **Projects** for a quick notebook without choosing a project. Choose **Move to project** to keep it. A scratch notebook keeps its Python environment when it moves. Save a project template and run an offline replay under **Projects → Tools**.

## Reproduce a workflow

The guides for [acquisition](acquisition/historical-data.md), [normalization](normalization/index.md), [merge](merge.md), [conversion](conversion.md) and the [pipeline](pipeline.md) walk through each workflow.

Choose **View Python** on a saved recipe to inspect the [Python workflow](../python/index.md), copy code or create a notebook for a research project. Review the plan in the notebook before requesting execution. To study an existing publication without processing it again, follow the selection steps below. To reuse a notebook as a project template, start with a standalone notebook. A notebook tied to a reviewed selection belongs to its original research project.

In a saved import or registration recipe, choose **Edit recording selection**. Select up to 32 files per change. Compare **Preview additions** and **Preview replacement** before using **Save reviewed selection**. Saving changes the recipe only. For external files, approve the source directory with `FINTHESIS_RECORDING_ROOTS` before launching Studio. Use `FINTHESIS_DATA_ROOTS` for approved storage destinations. See [application configuration](../reference/configuration/application.md#edit-from-studio).

## Load one market

Studio can list an exchange's instruments before you download their history.

1. Open **Markets** and select **Sync markets**.
2. Choose Bybit and linear, then **Load missing metadata**.
3. Select **Review request**, check it, then **Confirm provider request**.

You can browse local data while this runs. If one provider scope fails, the others remain usable. To refresh market statistics, use **Refresh observations**. See [market discovery](markets/index.md).

## Review a workflow

In **Workflows**, choose a family, then a recipe under **Managed recipe**. On **Home**, **Review the Bybit recipe** opens `bybit_quickstart`.

| Action | What it does |
| --- | --- |
| **Validate** | Checks the saved recipe. |
| **Plan** | Shows what the recipe needs, for acquisition and pipeline. |
| **Prepare** | Checks inputs and prepares jobs, for normalization, merge and conversion. |
| **Run** | Downloads or processes data. |

> [!WARNING]
> Workflow actions start as soon as you select them. There is no confirmation step for **Run**. Check the recipe, data types and dates first.

Studio runs only saved recipes. Follow progress in the console on the same page. After **Cancel**, wait for cleanup to finish.

If a run fails, read its report under **Runs** before trying again. See [inspect a run](inspection/runs.md).

## Watch execution in a terminal

Workflow runs show their progress in the browser and do not open a terminal window.

For other supported Engine operations, **Configuration** holds the **Native execution monitor** settings: **Open by default**, **Preferred terminal** (**System default**, **Ghostty** or **Konsole**) and **Keep terminal open after completion**. Where an active operation offers **Open monitor**, it opens the terminal view. On a desktop without a supported terminal, follow progress in **Background activity**.

Press `q` or Ctrl+C in the monitor window to detach. That does not cancel the work. See [monitor controls and outcomes](../reference/cli/engine.md#detach-or-cancel).

## Inspect local settings and storage

**Diagnostics** shows the environment and managed Engine status. In **Configuration**, compare an effective value with its source. Select an editable field, review the proposed change and apply it. Reset is available for eligible explicit settings and can restore an inherited pipeline value. If the file changed during review, refresh and check the new values before trying again.

Use [Configuration Explorer](../reference/configuration/explorer.md) to review linked changes to settings in one managed file. Restart Studio to use new application settings. Saved Engine settings apply to subsequent operations. Editor commands and custom settings files stay read-only. To offer alternative data directories, set `FINTHESIS_DATA_ROOTS` to a colon-separated list of existing absolute directories before starting Studio.

For pending Testing migrations, open **Diagnostics → SQLite registry → Review migration**. Verify the selected identity, confirm and restart Studio. Use **Storage → Review backup** before modifying the Testing registry. To rehearse restoration, open **Diagnostics → Restore a Testing backup** and enter the backup ID relative to `data/backups/`. Review the target and type the new disposable database name before confirming. The restore leaves the source registry in place.

To rebuild an Engine, open **Diagnostics → Build a managed Engine**. Review the target, job count and offline choice before confirming. Follow progress or request cancellation under **Run history**.

Open **Storage** to inspect raw archives and their recorded sizes. Check the selected registry and exact local copy before confirming verification or reconciliation. Both can change recorded status. Pruning or deleting a copy removes local bytes. Review its identity and the proposed action before confirming. See [storage maintenance](storage.md) for cleanup plans and [testing backups](../maintenance/database.md) for the limits of a registry copy.

## Save, stop and resume

Use **Notebooks** to search by notebook name or project. Selecting a card shows its details. Opening the editor is a separate action.

Save your work in the editor. Closing a tab leaves the server running. In **Notebooks**, select the same notebook. Running sessions are listed under **Running now**. Studio tracks individual marimo notebooks and a JupyterLab server for the project. If the browser blocks the editor tab, choose **Return to notebook** (marimo) or **Return to JupyterLab**. The editor retains its own authentication and runs on a separate local port.

To end a session, save all notebooks and confirm **Stop** for a marimo notebook or **Stop JupyterLab** for the project. Kernel variables disappear. Files remain on disk. Wait for any processing to finish before pressing Ctrl+C in the Studio terminal. This stops Studio and its managed sessions. A separately launched `ft research open liquidity` has its own terminal and lifetime.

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

Studio can also restart itself, from **Restart Studio** on the Diagnostics page. It lists open notebooks and running jobs first, waits for jobs to finish, never force-stops anything, and brings the same tab back signed in.

Studio sets its database up by itself, when it starts or while it is open. It creates one only when nothing suggests there was data before: no datasets or manifests, database backups, leftover `-wal` or `-shm` files, run records, or a database Studio remembers. Otherwise it lists what it found and waits for **Check again** or a confirmed **Start with a new database**. Data that clearly belongs to the other environment does not count.

A database waiting for migrations is updated the same way: backed up to `data/backups/before-update-*/`, the copy checked, then migrated as one transaction. It waits while a job, notebook or another process uses the database, and stops if the backup or update fails. A database that is damaged, unreachable, newer or a different one is explained and left unchanged. Command-line commands never do any of this. To go back to a backup, stop Studio and copy the backed-up file over the one in `data/database/`, after moving aside any `-wal` and `-shm` files beside it.

In **Diagnostics**, check the environment before opening the other registry in a new tab. Your current operations stay with their original registry. An additional server started from Studio shares the lifetime of the launching process.

> [!IMPORTANT]
> Keep sign-in links and browser sessions private. Never forward the listener or include links or cookies in issue reports. A kernel runs code with your account’s privileges. Inspect unfamiliar notebook sources before you run them.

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
| Notebook saved but the editor failed | Keep the saved notebook. Check the diagnostics, then open it from **Notebooks**. |
| Setup cell rejects a selection | Check the registry UUID, data root, membership and files. [Review the selection again](../research/reviewed-selection.md) and choose a fresh name if the intended inputs changed. |

See [Studio architecture](../development/studio.md) for the application boundaries and the [CLI index](../reference/cli/index.md) for automation.
