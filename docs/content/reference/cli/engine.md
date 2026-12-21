# Managed Engine commands

Plan, build and inspect Forge-managed executables. [Workflow and prerequisites](../../development/setup.md#build-the-executable-forge-will-use) · [Shared CLI behavior](index.md)

## Approved targets

| Target | Binary installed in `.bin/` | Default build | Features | Smoke check |
| --- | --- | --- | --- | --- |
| `normalize` | `finthesis-normalize` | Yes | `historical,monitor-tui` | Help advertises `--batch` |
| `merge` | `finthesis-merge` | Explicit target | `historical,monitor-tui` | Help advertises `--validate-job` |
| `convert` | `finthesis-convert` | Explicit target | `historical,monitor-tui` | Help advertises `--job` |

A build uses the locked Cargo release profile on Linux or macOS and installs a separate checksum-pinned copy. A dry run reports the proposed command, compiler, destination and missing prerequisites without invoking Cargo or rustc. The `--target <rustc-host>` placeholder is resolved at build time. `--offline` uses cached dependencies and `--jobs` requires a positive integer. See [the target registry](https://github.com/flowdrivenml/finthesis/blob/main/forge/historical/engine/managed.py).

## Native execution monitor

Use the Rust monitor to follow a computation while it runs. The default CLI prints ordinary progress. To watch the [Bybit Quick Start](../../getting-started/quickstart.md) in the current terminal, use the following command **instead of** the ordinary run. It can download archives and write managed data.

```bash
ft pipeline run bybit_quickstart --tui
```

### When to use `--tui`

Choose the command that matches your input. Replace `NAME` with a managed recipe, `REFERENCE` with a supported recipe or prepared input, and `RUN_ID` with the original pipeline ID. Use the same registry as the inputs.

| Command | What to watch |
| --- | --- |
| [`ft normalize execute NAME --tui`](normalize.md#execution) | Source processing after persistent preparation |
| [`ft normalize run REFERENCE --tui`](normalize.md#execution) | Recipe or prepared batch execution |
| [`ft merge run REFERENCE --tui`](merge.md#execution) | Input checks, timeline processing and partition validation |
| [`ft convert run REFERENCE --tui`](convert.md#ft-convert-run) | Historical reference processing, conversion and validation |
| [`ft pipeline run NAME --tui`](pipeline.md#ft-pipeline-run) | The processing stages reached by the pipeline |
| [`ft pipeline resume RUN_ID --tui`](pipeline.md#ft-pipeline-resume) | Remaining work after checking the retained run |

The flag requires interactive standard input, output and error streams, a terminal other than `TERM=dumb` and [`presentation.mode`](../configuration/application.md) set to `progress`. Omit it for redirected output, automation, `--json`, `--dry-run` and `--stop-after normalize.prepare`. Acquisition, planning and registration have no separate Rust dashboard.

### Detach or cancel

| Where you started | Close the monitor | Request cancellation |
| --- | --- | --- |
| CLI with `--tui` | Press `q`. Keep the command terminal open until the command exits. | Press Ctrl+C in the command terminal. |
| [Studio](../../workflows/studio.md#watch-execution-in-a-terminal) | Press `q` or Ctrl+C in the separate window, or close it. | Use **Background activity** in Studio. |
| [Python](../../python/execution.md#open-a-native-monitor) | Press `q` or Ctrl+C in the separate window, or close it. | Cancel the owning task and await cleanup. |

Cancellation is cooperative. The Engine may have committed files before receiving the request. Check the [run report](../../workflows/inspection/runs.md) and current publication state before recovery.

### Interpret the display

While a stage runs, use ↑ and ↓ to move through sources or details. Press Enter to switch between overview and detail, then Backspace to return. Normalization and conversion provide keyboard help with `?`. Use Shift and the arrow keys to pan a small terminal. Escape detaches the viewer.

A single window follows the active pipeline. If you keep it open after completion, the top line shows the application outcome. The last Engine frame can show a successful file commit even if later registration failed. Check the [run report](../../workflows/inspection/runs.md) for the next action.

The observer samples progress. Short phases may pass between updates. Source records, physical rows and logical events count different things. A source completing does not establish that its job published successfully. Reuse can avoid a computation entirely.

### Follow one pipeline

These Ghostty captures follow a test run with six local archives and two instruments. They show three stages of one operation. The top line tracks the whole pipeline.

![Normalization showing all six sources settled and one committed job](../../assets/screens/monitor-normalize.png)

**Normalization** has committed one job. Compare the source rows with the committed count. Staging a row alone does not establish that it was written to a verified publication.

![Merge writing Parquet with four of eight partitions done and one active worker](../../assets/screens/monitor-merge.png)

**Merge** has written 240,000 of 360,000 output events. Four partitions have finished. The two-worker cap is a configuration limit, while the active count describes this instant.

![Conversion showing three unavailable valuations, one missing reference and two stale references](../../assets/screens/monitor-convert.png)

**Conversion** published its files with three unavailable valuations. One observation had no reference and two had stale references. The large counters use rounded display units. Use [conversion evidence](../../workflows/conversion.md) for precise accounting and the indexed output reference.

### If no window appears

- The CLI uses the current terminal. Keep all three standard streams attached and use `presentation.mode = "progress"`.
- Studio and Python need a local desktop to open another terminal. On Linux, check `DISPLAY` or `WAYLAND_DISPLAY`. The default launcher looks for `xdg-terminal-exec`, `x-terminal-emulator`, Konsole, Ghostty, GNOME Terminal or xterm. On macOS, Ghostty can also be found in `/Applications`. An explicit Ghostty or Konsole preference requires that application.
- If the viewer fails to open, check the owning operation before retrying. Studio keeps the operation status and Python includes launch warnings in `result.warnings`.

Use `ft engine status` to verify the installed targets. The observer uses the managed normalizer even when viewing a merge or conversion. Follow the [installation guide](../../getting-started/installation.md#upgrade-an-existing-installation) to refresh an older build. The retained operation report is the place to check verification, registration and converted output indexing.

## Synopsis and arguments

### `ft engine status`

```text
ft engine status [-h]
```

### `ft engine runtime`

```bash
ft engine runtime --help
ft --json engine runtime pipeline
```

Choose one operation. Output includes the effective settings and the source
path. Pipeline output includes the stage settings and source TOML hashes.
This command uses the managed binaries and works without a database connection.
[Runtime schema and inheritance](../runtime.md)

### `ft engine build`

```text
ft engine build [-h] [--dry-run] [--offline] [--jobs JOBS]
                                [target]
```

| Argument or option | Parser contract |
| --- | --- |
| `target` | Optional. |
| `--dry-run` | Default `false`. |
| `--offline` | Default `false`. |
| `--jobs` | Optional. |

## Understand Cargo Build Options

The managed Engine builder uses Cargo internally.

For the historical normalizer, the approved build configuration includes:

| Setting | Value |
|---|---|
| Cargo package | `finthesis-engine` |
| Cargo binary | `finthesis-normalize` |
| Build profile | Release |
| Default Cargo features | Disabled |
| Approved features | `historical,monitor-tui` |
| Dependency lockfile | Enforced with `--locked` |

These settings are managed by Forge.

You do not need to provide the corresponding Cargo arguments manually.

### Why use release builds?

Rust supports different compilation profiles.

Debug builds prioritize development convenience, while release builds apply optimizations intended for execution performance.

Historical normalization can involve large workloads, so the managed normalizer uses the release profile.

### What are Cargo features?

`historical` enables historical processing. `monitor-tui` adds the Rust terminal renderer with Ratatui and Crossterm. The managed targets include both features. Ordinary commands can still run headlessly. For a development build without the renderer, follow the [Cargo instructions](../../development/setup.md#build-the-executable-forge-will-use).

### Why disable default features?

A Rust package may contain functionality that is not required by every executable.

By disabling default features and explicitly enabling the required ones, the managed build can select a narrower configuration.

This helps avoid unintentionally including unrelated optional functionality.

### Why use `--locked`?

Cargo uses a lockfile to record resolved dependency versions.

The managed build uses:

```text
--locked
```

This tells Cargo to use the existing dependency lockfile without updating it.

If the lockfile needs changes that the build is not permitted to make, Cargo reports an error.

This helps keep builds consistent with the repository's recorded dependencies.

However, a lockfile does not guarantee identical compiled bytes across different operating systems, compilers, or build environments.

---

<a id="how-marketforge-installs-compiled-engines"></a>

## How FinThesis Installs Compiled Engines

Once Cargo successfully compiles an approved target, Forge installs it into the managed `.bin/` directory.

This installation process includes several safeguards.

### The executable is checked before installation

Forge performs a non-processing startup check using the compiled executable's help interface.

The purpose is to verify that the selected executable can start and respond as expected.

This is sometimes called a **smoke test**.

For example, the managed normalizer is expected to respond to its supported non-processing help invocation.

A failed smoke check prevents the build from being accepted as a successful managed installation.

### Why check the executable?

Successful compilation proves that Cargo produced an executable.

However, it does not necessarily prove that the executable can start correctly in the current environment.

A smoke check provides an additional verification step before installation.

It is deliberately limited to non-processing behavior.

It does not execute normalization, read historical archives, or publish datasets.

### Existing installations are protected

Forge prepares and checks the new executable before replacing an existing managed binary.

The executable replacement is performed atomically.

This reduces the risk of leaving a partially copied executable as the installed binary.

If the build or pre-installation checks fail, an existing installation is preserved rather than deliberately replaced by the failed candidate.

### Concurrent builds are controlled

Forge uses a file lock to prevent competing managed installers from modifying the same installation state at the same time.

This helps protect the managed binary directory when multiple commands attempt to build or install engines concurrently.

### Why not copy Cargo output manually?

Manually copying an executable into `.bin/` bypasses the managed installation process.

The copied file may not match the recorded build information.

This can cause `ft engine status` to report a checksum or metadata problem.

Use:

```bash
ft engine build normalize
```

or:

```bash
ft engine build merge
```

to create supported managed installations.

---

## Build Information and the Manifest

FinThesis keeps a record of its managed Engine installations.

This information is stored in:

```text
.bin/manifest.json
```

<a id="why-does-marketforge-need-a-manifest"></a>

### Why does FinThesis need a manifest?

Imagine compiling the normalizer today and then updating the Rust source code next week.

You may want to know which executable is currently installed and how it was built.

The manifest helps answer questions about the installed binary.

For example, it can record:

- The selected build target.
- The Rust toolchain used.
- The enabled Cargo features.
- The target host.
- The installed executable.
- The executable's file size.
- The SHA-256 checksum.
- The result of the startup smoke check.
- Build-related timestamps.
- Repository revision and dirty-state information.

These details help FinThesis verify the installed executable and provide useful information when investigating a build.

### What is an executable checksum?

A SHA-256 checksum is calculated from the executable's contents.

If the installed file changes, its checksum will normally change as well.

FinThesis records the checksum during installation.

Later, it can compare the current executable against the recorded value.

This helps detect unexpected file changes.

### Does the manifest prove which source code produced the binary?

Not completely.

The manifest retains repository revision and dirty-state information.

However, this does not represent an exact snapshot of every modified source file used during compilation.

For example, a repository may contain uncommitted changes when the engine is built.

The manifest can indicate that the working tree was dirty, but that information alone does not reconstruct the precise source contents.

For reproducible engineering investigations, retain the relevant source revision and build environment separately.

### Should you edit the manifest manually?

No.

The manifest belongs to the managed build system.

Manually changing it can make the recorded installation information inconsistent with the actual executable.

If the manifest is missing, damaged, or inconsistent, use the supported build command to recreate a valid installation.

---

## Check Installed Engines

After building an engine, you should verify that FinThesis recognizes the installation.

Use:

```bash
ft engine status
```

This command inspects the managed Engine installation state.

### Why check engine status?

An executable may exist on disk but still be unsuitable for managed execution.

For example:

- Its manifest may be missing.
- The recorded checksum may not match.
- The executable may no longer have the correct permissions.
- The path may have been replaced by an unsafe symbolic link.
- The recorded installation information may be malformed.

FinThesis therefore checks more than the presence of a filename.

### What does status inspect?

The status command examines the installed targets and their retained build information.

It can distinguish conditions such as:

| Condition | Meaning |
|---|---|
| Missing installation | The managed executable is not installed. |
| Missing metadata | The executable or its installation record is incomplete. |
| Invalid metadata | The manifest cannot be interpreted correctly. |
| Non-executable file | The installed file cannot be executed as required. |
| Unsafe path | The installed path does not satisfy the managed-file safety checks. |
| Checksum mismatch | The current executable differs from its recorded checksum. |
| Verified installation | The applicable file and metadata checks passed. |

The exact status fields should be read from the command's output.

### Does status run the executable?

No.

**`ft engine status` is a read-only inspection command.**

It does not execute the installed Engine binary.

Instead, it checks the recorded installation metadata and the relevant filesystem properties.

This makes it useful when investigating an unknown or potentially damaged installation.

<a id="does-status-require-postgresql"></a>

### Does status require SQLite?

No.

Engine status works without a registry connection or historical market-data files.

It inspects the managed installation in the project workspace.

### Check after building

A normal sequence is:

```bash
ft engine build normalize
ft engine status
```

Confirm that the normalizer appears as a verified managed installation.

After building the merger, run the same status command to inspect the managed targets.

---

## What Happens When a Build Changes?

As FinThesis evolves, the Rust source code may change.

For example, you might update:

- Historical normalization logic.
- Trade decoding.
- Order-book reconstruction.
- Merge behavior.
- Processing integrity checks.
- Engine command-line behavior.

These source changes are not automatically applied to an executable that was compiled earlier.

### Source code and compiled binaries are different

Consider the following:

```text
Rust Source Code
      |
      v
   Compile
      |
      v
Installed Binary
```

Once compiled, the binary contains the code produced by that build.

Editing the Rust source afterward does not modify the installed executable.

### Rebuild after changing Engine code

If you change Rust code used by the normalizer, rebuild it:

```bash
ft engine build normalize
```

If you change code used by the merger, rebuild that target:

```bash
ft engine build merge
```

The managed builder compiles and installs a new executable using the supported build configuration.

### Does `ft engine status` detect every source change?

No.

Status verifies the installed binary against its recorded installation information.

It does not perform a complete comparison between the current Rust source tree and the exact source contents used during compilation.

For example, an installed binary may still pass its checksum verification after you edit the Rust source code.

This means:

**A verified installation is not necessarily a build of the latest working-tree changes.**

Rebuild after making changes that should affect the Engine.

### Does Forge rebuild automatically before normalization?

No.

Managed normalization does not automatically compile the Engine.

This is intentional.

Compilation and historical processing are separate operations.

It prevents a normalization request from unexpectedly starting a potentially expensive Rust build.

Make sure the required executable is installed before running the corresponding workflow.

---

## Understanding Engine Compatibility

A successful build is necessary, but it does not prove that every historical processing request will succeed.

For example, Forge prepares normalization jobs using a defined contract.

The Rust Engine must understand the prepared job format and support the requested source interpretation.

### Build validity and processing compatibility are different

Consider these checks:

| Check | What it establishes |
|---|---|
| Cargo compilation | The selected Rust target compiled successfully. |
| Startup smoke check | The executable responded to the expected non-processing invocation. |
| Engine status | The installed file matches its recorded installation information. |
| Prepared-job validation | The Engine understands the submitted processing contract. |
| End-to-end execution | The requested workload was actually processed. |
| Output verification | The produced artifacts satisfy the applicable output checks. |

These checks establish different things.

For example, a normalizer can compile successfully while a particular profile or prepared batch is invalid.

Similarly, a successfully processed source does not automatically establish complete historical market-data coverage.

### When should you rebuild?

Rebuild the relevant executable when:

- Updating Engine code.
- Switching to a repository revision with relevant Engine changes.
- Changing the approved build configuration.
- Repairing a damaged installation.
- Investigating a suspected binary mismatch.

### When should you investigate the processing configuration?

If the installed Engine is verified but normalization rejects a particular job, investigate the processing request.

For example, the issue might involve:

- An unsupported profile.
- Missing historical instrument specifications.
- An invalid prepared batch.
- Incorrect source metadata.
- A source-data integrity failure.
- An unsupported output or merge layout.

Rebuilding the Engine does not automatically correct these problems.

Use the relevant normalization or merge diagnostics to identify the actual failure.

---

## Repair an Engine Installation

Sometimes an installation becomes inconsistent.

For example, the executable might have been modified after installation or the manifest may no longer match the file.

FinThesis is designed to detect these situations.

### Step 1: Inspect the installation

Run:

```bash
ft engine status
```

Review the reported state of the affected target.

### Step 2: Identify the problem

Common conditions include:

| Problem | What it means |
|---|---|
| Missing binary | The executable was not installed or is no longer present. |
| Missing manifest | The recorded installation metadata is unavailable. |
| Checksum mismatch | The executable contents differ from the recorded version. |
| Non-executable file | The file does not satisfy executable-file requirements. |
| Unsafe symbolic link | The managed path fails the safety checks. |
| Invalid manifest | The installation metadata is malformed or inconsistent. |

### Step 3: Rebuild the target

For the normalizer:

```bash
ft engine build normalize
```

For the merger:

```bash
ft engine build merge
```

The managed builder creates a new executable and installation record.

### Step 4: Verify the repaired installation

Run:

```bash
ft engine status
```

Confirm that the affected target is now verified.

### Why not manually repair the manifest?

The executable and manifest describe one managed installation.

Changing only one can create another mismatch.

Use the build command so that compilation, executable verification, installation, and metadata recording follow the supported process.

### What if installation was interrupted?

Although the executable replacement itself is atomic, the binary and manifest are installed as separate filesystem updates.

An interruption between those updates can leave an executable and manifest that do not match.

FinThesis can detect this condition during status inspection.

A new managed build is the supported repair path.

---

## Troubleshooting Engine Builds

Build problems can occur because of missing tools, unavailable dependencies, compiler errors, or installation inconsistencies.

The appropriate solution depends on where the build fails.

### Rust compiler not found

**Possible cause:** Rust is not installed or the compiler is unavailable in your terminal environment.

Check:

```bash
rustc --version
```

And:

```bash
cargo --version
```

Install or configure a compatible Rust toolchain before retrying.

### Unsupported Rust edition

**Possible cause:** The installed Rust compiler is too old to support edition 2024.

FinThesis Engine uses Rust edition 2024.

Inspect the installed version:

```bash
rustc --version
```

Update the toolchain to a compatible version.

### Cargo dependencies cannot be downloaded

**Possible cause:** Network access is unavailable, a dependency source cannot be reached, or required dependencies are missing from the local cache.

Inspect the Cargo error.

If you intentionally require an offline build, use:

```bash
ft engine build normalize --offline
```

However, this succeeds only when the required dependencies are already available locally.

### Offline build fails

**Possible cause:** Cargo cannot find a required dependency in its local sources.

Offline mode does not download missing packages.

You may need to prepare the dependency cache in an environment with network access before attempting the offline build again.

### Cargo reports a lockfile problem

**Possible cause:** The current dependency declarations and lockfile are inconsistent.

Managed builds use `--locked`.

This prevents the build from silently updating the dependency lockfile.

Inspect the reported dependency or lockfile problem.

Do not remove `--locked` from the managed build simply to hide an unresolved repository inconsistency.

### Compilation runs out of memory

**Possible cause:** The selected compiler parallelism exceeds available system resources.

Try a smaller job count:

```bash
ft engine build normalize --jobs 2
```

Or:

```bash
ft engine build normalize --jobs 1
```

Reducing parallel compiler jobs can lower memory pressure.

It does not guarantee that every compilation will fit on a resource-constrained machine.

### A custom Cargo target directory is configured

FinThesis respects the applicable Cargo build artifact paths.

The managed builder resolves the compiled executable rather than assuming it always appears in one fixed Cargo directory.

The installed executable still goes into the project-local `.bin/` directory.

If the build cannot locate the expected output, inspect the selected target and Cargo configuration.

### Cargo is configured for another platform

Forge checks `CARGO_BUILD_TARGET` and direct `build.target` settings in
Cargo configuration. It searches from the `engine/` working directory
through its ancestors, then the effective `CARGO_HOME` (normally
`~/.cargo`). A configured foreign target stops the build. Use a single
native target or remove the override.

Forge selects the compiler from `RUSTC`, `CARGO_BUILD_RUSTC`, direct
`build.rustc` settings or the executable search path, in that order.
It reads the host from that compiler’s `-vV` output, passes the selected
compiler to Cargo through `RUSTC` and pins the reported triple with
`--target`. The manifest records the compiler and Cargo version output.
These checks assume a trusted local toolchain and any configured wrappers.

### The build succeeds but installation fails

**Possible cause:** The startup smoke check, executable installation, workspace permissions, or another managed installation safeguard failed.

Inspect the reported error.

The installer checks the candidate executable before accepting it.

Do not assume that successful Cargo compilation alone means the managed installation succeeded.

### The executable is missing

Inspect:

```bash
ft engine status
```

If the normalizer is missing, build it:

```bash
ft engine build normalize
```

For the merger:

```bash
ft engine build merge
```

### Engine status reports a checksum mismatch

**Possible cause:** The installed executable changed after its installation record was written.

Rebuild the affected target using the managed builder.

For example:

```bash
ft engine build normalize
```

Then check the installation again.

### Engine status reports missing metadata

**Possible cause:** The installation manifest is missing or inconsistent.

Use the supported build command to recreate the managed installation.

Do not manually invent checksum values or metadata entries.

### The Engine is verified but normalization fails

A verified Engine installation does not guarantee that every processing request is valid.

Inspect the normalization result and the relevant Engine diagnostics.

Possible causes include invalid profiles, missing instrument specifications, unsupported source formats, or data-integrity failures.

See [Historical Normalization](../../workflows/normalization/index.md).

### The merger is installed but rejects a dataset

The merger only supports compatible input formats and layouts.

Inspect the merge preparation result and supported compatibility rules.

The presence of a verified merger executable does not make an unsupported input layout eligible.

See [Historical Merge](merge.md).

---
