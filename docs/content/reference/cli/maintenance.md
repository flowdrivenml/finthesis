# Configuration and maintenance commands

Inspect configuration, initialize workspace services, migrate and back up or restore registry state. [Workflow and prerequisites](../../maintenance/index.md) · [Shared CLI behavior](index.md)

## Synopsis and arguments

### `ft init`

```text
ft init [-h] [--testing | --production] [--silent]
        [--exchange EXCHANGE] [--market MARKET] [--missing]
```

| Argument or option | Parser contract |
| --- | --- |
| `--testing`, `--production` | Mutually exclusive. Defaults to production. |
| `--silent` | Default `false`. |
| `--exchange EXCHANGE` | Limit collection to the selected exchange. Repeat for additional exchanges. |
| `--market MARKET` | Limit collection to the selected market category. Repeat for additional categories. |
| `--missing` | Skip fresh catalogue scopes and check retained historical evidence. |

### `ft doctor`

```text
ft doctor [-h] [--testing | --production]
```

| Argument or option | Parser contract |
| --- | --- |
| `--testing`, `--production` | Mutually exclusive. Defaults to production. |

Doctor is a read-only readiness assessment. It checks these areas together and
expands the findings that need attention.

| Area | What Doctor checks |
| --- | --- |
| Environment | Supported Python, workspace root, and application TOML parsed with the Forge settings schema. Omitted configuration uses built-in defaults. |
| Database | SQLite file selection, registry UUID and purpose, required schema objects, migration checksums and pending migrations. |
| Rust Engines | Managed normalize, merge and convert binaries, installation checksums, and recorded smoke-test evidence when available. Doctor uses the installation inventory without launching a binary. |
| Storage | Resolved data root, directory and mount access, and filesystem capacity. A missing directory can report capacity from its nearest existing parent while writability remains unverified. Less than 1 GiB free is a warning. |

A green **✓** indicates a passed check. Yellow **!** indicates a warning, red
**✗** indicates a failed check, and **?** indicates an unknown result. Dependent
database checks remain unknown when an earlier prerequisite blocks inspection.
Recommendations use the selected environment and include migration commands
only when local history permits them or the registry is cleanly uninitialized.

| Readiness | Meaning | Exit |
| --- | --- | --- |
| Ready | Required checks passed | 0 |
| Ready with warnings | Required checks passed with nonblocking findings | 0 |
| Not ready | A required check failed | 1 |
| Indeterminate | A required check could not be established | 1 |

Invalid CLI usage exits 2. The default environment is production. Use
`--testing` to inspect the testing registry explicitly.

```bash
ft doctor
ft doctor --testing
ft --json doctor
ft --json doctor --testing
```

JSON retains `checked_at`, Python and database fields, migration lists,
storage observations and the Engine inventory.
It adds `environment`, `project_root`, `readiness`, `summary`, and the
individual `checks` with stable IDs and status values. Unavailable storage
observations use null. Use the individual database checks to interpret an
empty migration list when inspection was blocked.

Review [Forge application settings](../configuration/application.md),
[database prerequisites](../../getting-started/installation.md#select-a-sqlite-registry),
and [managed Engine setup](engine.md) as directed by the report.

### `ft config show`

```text
ft config show [-h]
```

### `ft database backup`

```text
ft database backup [-h] --testing backup_path
```

| Argument or option | Parser contract |
| --- | --- |
| `--testing` | Required. |
| `backup_path` | Required. New backup directory or existing verified backup for restore. |

### `ft database restore`

```text
ft database restore [-h] --testing --destination DESTINATION
                                    --disposable-testing
                                    backup_path
```

| Argument or option | Parser contract |
| --- | --- |
| `--testing` | Required. |
| `backup_path` | Required. New backup directory or existing verified backup for restore. |
| `--destination` | Required. Fresh finthesis_restore_<hex> disposable database only. |
| `--disposable-testing` | Required. |

### `ft database migrate`

```text
ft database migrate [-h] (--production | --testing)
```

| Argument or option | Parser contract |
| --- | --- |
| `--testing`, `--production` | Choose exactly one environment. |

### `ft database status`

```text
ft database status [-h] [--testing | --production]
```

Status reports missing schemas even when migration history is current. The success message requires an initialized registry, all required schemas and no pending migrations.

| Argument or option | Parser contract |
| --- | --- |
| `--testing`, `--production` | Mutually exclusive. Defaults to production. |

## Application configuration

You do not have to use the default application configuration path.

FinThesis supports selecting a configuration file explicitly through the global `--config` option.

For example:

```bash
ft --config ./workspace-settings.toml config show
```

This loads the application settings from:

```text
./workspace-settings.toml
```

The option must appear before the main command.

### Why use a separate configuration?

You may want different settings for different environments.

For example:

- A development environment with a small data root.
- A workstation with a larger local storage directory.
- A separate research environment with different HTTP limits.

Instead of repeatedly editing one file, you can keep separate application configurations and select the appropriate one when invoking FinThesis.

### JSON output

You can inspect the selected configuration in JSON:

```bash
ft --config ./workspace-settings.toml --json config show
```

The result includes the selected public settings and their resolved paths.

The SQLite registry is selected by project root and environment. The settings file contains no database login.

### Application settings are not acquisition recipes

The global `--config` option selects application settings.

It does not select an acquisition recipe.

For example:

```bash
ft acquisition map bybit-btc-20261027 --testing
```

uses a named acquisition recipe.

Meanwhile:

```bash
ft --config ./workspace-settings.toml \
    acquisition map bybit-btc-20261027 \
    --testing
```

uses the specified application settings while still selecting the named acquisition recipe.

These are two different configuration responsibilities.

---

<a id="database-management"></a>

## Database

<a id="database-credentials"></a>

### Registry files

Forge opens the SQLite registry under `data/database/` in the selected workspace. On fresh installs, Production uses `finthesis.sqlite3`. Testing uses `finthesis_test.sqlite3`. Neither requires a password. Check the [file selection rules](../../getting-started/installation.md#select-a-sqlite-registry) before applying changes.

### Database identity protection

A testing operation expects the file `finthesis_test.sqlite3` or its recognized legacy filename, an internal purpose of `testing` and a valid registry UUID. Production expects the production filename and purpose. The UUID distinguishes two registries even when they have the same purpose and contain the same numeric dataset IDs. A run pinned to one registry cannot simply resume against another.

The [file selection checks](https://github.com/flowdrivenml/finthesis/blob/main/forge/shared/database/connection.py) reject a symlink at the registry or its parent, an unexpected filename and a file with multiple hard links. Keep a dedicated registry file for each environment.

## Check the Database Status

Run `ft database status --testing` before using a new checkout. For structured output, place `--json` before the command family.

```bash
ft --json database status --testing
```

### What does the status command check?

| Field | Interpretation |
| --- | --- |
| `database`, `environment` | Selected name and requested environment. For testing these are `finthesis_test` and `testing`. |
| `initialized` | Whether Forge recognized registry metadata and identity. Check the other fields before starting work. |
| `database_id`, `purpose` | Registry UUID and purpose. Both are null for a missing file. |
| `applied`, `pending` | Ordered core migration versions already recorded and still required by this checkout. |
| `missing_schemas` | Expected schema groups on an empty workspace, or missing SQLite objects when inspecting an initialized registry. |

A successful inspection can describe an uninitialized database. For example, with just core migration 1 in the checkout, a missing testing file gives `initialized = false`, `applied = []` and `pending = [1]`. After a successful first migration the same command reports a UUID, purpose `testing`, `applied = [1]`, `pending = []` and `missing_schemas = []`. The UUID varies by workspace.

### Does checking status modify anything?

[Status inspection](https://github.com/flowdrivenml/finthesis/blob/main/forge/shared/database/status.py) leaves a missing database absent. It reads an existing registry in a read-only transaction and checks the recorded history and foreign key consistency. It applies no migrations and performs no exchange requests.

### What if the database has pending migrations?

Confirm that the selected workspace and registry are the intended ones. Review the pending versions and preserve a recovery copy before updating a populated workspace. A history mismatch, missing object or failed integrity check requires investigation. Applying pending updates alone cannot establish that an inconsistent registry has been repaired.

## Update the Database Schema

### What is a migration?

A migration is a numbered SQL file that advances the registry schema. Version numbers start at one and must be consecutive. The database records the version, filename and SHA-256 checksum of the exact file bytes for each applied migration. See [migration loading and verification](https://github.com/flowdrivenml/finthesis/blob/main/forge/shared/database/migrations.py).

### Apply pending migrations

Choose exactly one environment. The following command updates the testing registry. Use `ft database migrate --production` only when you intend to change production.

```bash
ft database migrate --testing
```

Forge can create the registry directory and file. It starts an immediate SQLite transaction, initializes metadata for an empty database and verifies the identity and applied history. It applies pending files in order and checks expected objects and foreign keys before committing. It then requests write-ahead logging. If that last step fails, inspect the database again before retrying because the schema transaction may already have committed.

### Why are migration checksums important?

The recorded history must match an unchanged prefix of the migration files. An edited SQL file, a changed filename or a checkout missing a previously applied version can make that check fail. Preserve the registry and locate the matching source revision. Never rewrite a stored checksum to hide the discrepancy.

### What if the database is already up to date?

The migration report distinguishes newly applied versions from those previously present. When no versions are pending, the command can still verify the existing registry. It leaves the migration history in place.

### Verify the migration result

```bash
ft database status --testing
ft doctor --testing
```

Confirm the intended purpose, a populated identity, no pending migrations and no missing objects. Doctor also checks environment prerequisites outside the registry. A current registry says nothing about market catalogue coverage or the presence of referenced Parquet files.

### When should I run migrations?

Migrate when preparing a workspace manually or when a new checkout requires additional versions. The standard installer already performs this stage. Use `ft init` separately when you intend to collect and enrich market metadata and refresh rankings.

---

<a id="environment-checks"></a>

## What does initialization do?

FinThesis provides a command that performs several setup and market-information tasks together:

```bash
ft init --testing
```

The standard installer prepares the local registry without waiting for external exchanges. A full `ft init` collects catalogue data and updates rankings. Reading an existing local publication does not require either step.

### Initialize one market

To work with Bybit linear instruments in the default registry, request just that scope.

```bash
ft init --exchange bybit --market linear --missing
```

Using any of `--exchange`, `--market` or `--missing` limits initialization to catalogue synchronization and historical enrichment. With `--missing`, a verified successful scope less than 24 hours old can supply cached metadata. FinThesis still checks historical evidence locally. Omit `--missing` to request a fresh synchronization of the selected scope.

Normalization reuses a turnover snapshot when available. Without one it can refresh statistics across synchronized scopes. To contact only Bybit for observations, refresh the scope explicitly before building the installed turnover policy from retained observations. The resulting ranking can also include eligible stored observations from other markets.

```bash
ft markets refresh --exchange bybit --market linear
ft markets rank build turnover
```

Check the published snapshot and its coverage before using it. See [market rankings](../../workflows/markets/rankings.md) for missing observations and partial universes.

<a id="why-does-marketforge-collect-market-information"></a>

### Why does FinThesis collect market information?

Suppose you want to work with historical BTCUSDT perpetual data from Bybit.

FinThesis needs information about the instrument, including its market identity and economic specifications.

Supported exchanges provide current instrument information through their APIs.

FinThesis can collect this information and store it in its catalogue.

It also maintains additional evidence used to prepare historical normalization jobs.

The full initialization workflow combines these tasks with database setup and standard ranking updates.

### What happens during initialization?

The full initialization workflow performs several stages.

| Stage | What happens |
|---|---|
| Application directories | Creates missing directories required by the application. |
| Database migrations | Testing initialization applies pending migrations. Production initialization requires a verified, up-to-date registry. |
| Catalogue collection | Retrieves current market metadata from supported exchange APIs. |
| Historical metadata enrichment | Adds or updates the supported historical instrument evidence. |
| Rankings | Refreshes and publishes standard turnover and volume rankings. |

These stages are related, but they solve different problems.

For example, database migrations prepare the registry structure.

Catalogue collection gathers information about markets.

Historical metadata enrichment helps establish the information required for historical processing.

Ranking updates produce market-selection results based on their supported inputs and policies.

### Initialization can contact external exchanges

Because initialization collects current market information, it can make network requests.

It requires access to the supported provider endpoints involved in that collection.

It may also take longer than a simple database migration because it performs multiple operations.

**Do not use `ft init` when you only need to inspect the configuration or apply database migrations.**

Use the narrower command for the task you actually need.

### Initialization does not download historical archives

The initialization workflow is concerned with application setup, market metadata, historical instrument evidence, and rankings.

It is not a replacement for historical archive acquisition.

If you want to download BTCUSDT trades and order-book archives, use the acquisition commands.

For example:

```bash
ft acquisition download bybit-btc-20261027 --testing
```

This assumes the named acquisition recipe already exists.

See [Historical Data Acquisition](acquisition.md) for the full workflow.

---

## What If Initialization Is Incomplete?

Initialization involves several independent operations.

For example, database migrations may succeed while a later exchange metadata request fails.

FinThesis can retain successfully completed work even when the overall initialization result is incomplete.

### A failed stage does not undo everything

Suppose initialization performs:

```text
Application directories       Complete
Database migrations           Complete
Catalogue collection          Complete
Historical metadata           Failed
Rankings                      Not completed
```

This is an illustrative sequence, not a reproduced run result.

The earlier successful stages may have already changed the application state.

You should not assume that an unsuccessful initialization automatically rolls back every completed operation.

### Inspect the failing stage

Review the initialization result.

Identify the stage that failed and read its reported error.

For example, the problem might involve:

- Database permissions.
- Network access to an exchange.
- Missing or conflicting market metadata.
- Incomplete historical specification evidence.
- Ranking prerequisites.

The appropriate next step depends on the actual failure.

### Should you run initialization again?

You can repeat initialization, but understand what it does.

A repeated run may collect newer market observations and publish new ranking snapshots.

It is not necessarily a no-op.

If only the database schema needs updating, use `ft database migrate --production` or `ft database migrate --testing`.

If only a particular market needs a metadata refresh, inspect the supported market-management commands rather than assuming the full initialization workflow is necessary.

### Initialization exit codes

The current initialization command uses these outcomes:

| Exit code | Meaning |
|---|---|
| `0` | The overall initialization completed successfully. |
| `1` | Initialization was unsuccessful or incomplete. |
| `130` | The operation was cancelled through the handled interruption path. |

For an incomplete result, inspect the individual stage information before retrying.

---

## Database Backups

## Why Is Database Restoration Restricted?

Restoring a database is potentially destructive.

A careless restore could overwrite existing registry information or cause a database to refer to the wrong filesystem artifacts.

FinThesis therefore restricts the current restore workflow to a **new, explicitly disposable testing database**.

It does not overwrite your existing testing database.

This is useful when you want to:

- Verify that a backup can be restored.
- Inspect an older registry state.
- Test database migrations against restored information.
- Investigate a problem without changing the original registry.

### What does disposable mean?

A disposable database is a separate database created for temporary or controlled testing.

For example:

```text
finthesis_test
```

may be your existing testing registry.

A restored copy might use a different name:

```text
finthesis_restore_a1b2c3d4
```

These are separate SQLite databases.

The restore command requires the destination to be new.

It refuses to overwrite an existing destination.

---

## What Happens During Restoration?

FinThesis checks the supplied backup before restoring it.

The workflow includes several important safeguards.

### Verify the backup

FinThesis checks that the backup is complete and that the expected backup files and configuration checksums are valid.

A damaged or incomplete backup is not treated as a valid restore source.

### Check the destination

FinThesis requires a fresh destination database.

If the destination already exists, the operation refuses to overwrite it.

This protects existing databases from accidental replacement.

### Restore the registry

Forge stages a verified SQLite snapshot beside the selected testing registry, checks the source identity and publishes the disposable copy without overwriting an existing file. See [backup and recovery](../../maintenance/database.md).

### Establish a new database identity

After restoration, FinThesis checks the restored testing identity and assigns a fresh database UUID.

This allows the restored database to be distinguished from the original source database.

### What happens to configuration files?

The backup's configuration snapshot remains in the backup directory.

It is not automatically copied into the active application configuration.

Review the backed-up settings before choosing whether to reuse them.

This prevents an old configuration from silently replacing your current workspace settings.

### What happens to raw archives and datasets?

They are not recreated by the database restore.

The restored registry may contain references to files from the original workspace.

Those files must exist and remain consistent with the restored metadata before the corresponding data operations can work as expected.

### What if restoration fails?

A failed restore can leave the new disposable database available for inspection.

Do not assume that every unsuccessful restore automatically removes all created resources.

Review the reported error and inspect the destination before deciding whether to retry.

For a new clean attempt, choose another unused destination name.

---

## Command Reference

See the [synopsis and arguments](#synopsis-and-arguments) for the accepted options. Check the effects below before choosing a command.

## Which Commands Change State?

Not every maintenance command performs the same type of work.

| Command | Database access | Network access | Can change state |
|---|---|---|---|
| `config show` | No | No | No |
| `database status` | Yes | No | No |
| `database migrate` | Yes | No | Yes |
| `doctor` | Yes | No | No |
| `init` | Yes | Yes | Yes |
| `database backup` | Yes | No | Writes backup files |
| `database restore` | Yes | No | Creates and restores a new database |
| `engine status` | No | No | No |

The table describes the main external-service and state-changing behavior of these commands.

For example, `init` may contact supported providers for metadata collection, while `database migrate` operates on SQLite without performing exchange discovery.

Similarly, `database backup` does not change the source registry but creates real files on disk.

### JSON output

The relevant maintenance commands support global JSON output.

For example:

```bash
ft --json database status --testing
```

```bash
ft --json init --testing
```

```bash
ft --json config show
```

The global `--json` option must appear before the command name.

JSON output can be useful for diagnostics and automation.

Remove private paths and sensitive configuration from logs before sharing them.

---

## Common Questions

## Common Configuration and Maintenance Problems

<a id="the-application-cannot-find-postgresql-credentials"></a>

### The registry is uninitialized

Confirm the project root and environment. Inspect file access and run `ft database status --testing` for the testing file. Only initialize it with `ft database migrate --testing` after confirming the destination. A fresh registry cannot reconstruct registrations from a different workspace.

### The testing database identity is rejected

**Possible cause:** The selected database does not have the required name or recorded testing identity.

Inspect:

```bash
ft database status --testing
```

Confirm that the selected file belongs to the intended testing database.

Do not bypass the identity check by modifying database metadata manually.

### The database has pending migrations

**Possible cause:** The current application expects schema updates that have not yet been applied.

Run:

```bash
ft database migrate --testing
```

Then inspect:

```bash
ft database status --testing
```

### A migration fails

**Possible cause:** Database permissions, a conflicting schema state, or an inconsistent migration history.

Inspect the reported migration error.

FinThesis validates migration names and checksums.

Do not rewrite previously applied migration files or remove migration-history records merely to make the command succeed.

Investigate the mismatch before retrying.

### Doctor reports an unwritable storage location

**Possible cause:** The current user cannot write to the inspected storage directory or its nearest existing parent.

Inspect the configured data root:

```bash
ft config show
```

Check the filesystem permissions and available space.

If necessary, configure an appropriate data root.

<a id="doctor-reports-missing-postgresql-tools"></a>

### Initialization cannot contact an exchange

**Possible cause:** Network access, provider availability, rate limits, or another provider-specific failure.

Review the initialization stage results.

Check which exchange or scope failed rather than assuming the entire catalogue is unavailable.

Completed stages may have retained useful information.

### Initialization reports incomplete historical metadata

**Possible cause:** The required historical instrument evidence could not be established for one or more scopes.

Inspect the enrichment result and its recorded reasons.

Do not invent historical contract values or extend specification validity without evidence.

Where appropriate, supply verified historical declarations through the catalogue workflow.

### Initialization rankings fail

**Possible cause:** Required market observations, conversion information, or ranking-policy conditions were not satisfied.

Inspect the ranking results independently from database migration and catalogue collection.

A ranking failure does not automatically mean earlier initialization stages failed.

See [Markets and Rankings](markets.md).

### Backup destination already exists

**Possible cause:** The backup command requires a new destination directory.

Choose an unused backup location.

Do not overwrite an existing backup without first reviewing and preserving it.

### Backup is incomplete

**Possible cause:** The backup process was interrupted or failed.

Do not assume that the presence of `registry.sqlite3` alone means the backup is valid.

Review the completion result and manifest.

Use a new destination for a clean retry.

### Restore destination is rejected

**Possible cause:** The destination already exists or does not follow the required disposable testing naming format.

Choose a fresh name such as:

```text
finthesis_restore_a1b2c3d4
```

The suffix must contain 8–32 lowercase hexadecimal characters.

### Restore fails after creating a database

**Possible cause:** A restore or verification step failed after the destination database was created.

The disposable database may remain available for inspection.

Review the error and destination state before retrying.

Do not assume an unsuccessful restore automatically removes every created resource.

---
