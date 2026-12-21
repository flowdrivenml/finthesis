# Manage database backups and restores

Create a consistent SQLite copy and check that you can restore it to a new, disposable destination. Keep the corresponding raw archives, Parquet files and manifests alongside your recovery plan.

> [!IMPORTANT]
> Backup and restore support the testing registry only. The backup includes registry metadata and a configuration snapshot. Preserve the referenced market data separately.

## Identify the registry before upgrading

Run `ft database status` and record the path, purpose and UUID. Use `ft database status --testing` for the separate testing registry. The managed names under `data/database/` are relative to the checkout, even with a custom storage root.

| Purpose | New file | Original file recognized in place |
| --- | --- | --- |
| Production | `finthesis.sqlite3` | `marketforge.sqlite3` |
| Testing | `finthesis_test.sqlite3` | `marketforge_test.sqlite3` |

The same rule applies to `finthesis.toml` and its predecessor `marketforge.toml` under `data/.config/forge/`. An upgrade reuses a single existing regular file. It rejects a legacy symlink or two competing names. Creating a second registry would split your history, and matching numeric publication IDs would no longer identify the same data.

If both exist, stop Studio, managed editors and any other writers. Preserve both complete sets, including SQLite sidecar files. Establish which belongs to the intended checkout from your backups and recorded identity before separating them. Never combine tables by ID, rename a live database or delete an unknown file. Check status and the original UUID again before running a new operation.

## Back up and restore the registry

For a browser backup, start `ft studio --testing`, open **Storage** and select **Review backup**. Check the registry UUID and destination before confirming. The new directory under `data/backups/` contains a private copy of registry metadata and configuration. Store it separately from the machine you are protecting. Use the CLI below for a custom backup destination. To exercise a restore in Studio, choose **Diagnostics → Restore a Testing backup**, enter the backup ID under `data/backups/` and review the new disposable database name before confirming.

### Create a Database Backup

Choose a new directory outside the managed configuration, raw data and dataset roots. Replace `BACKUP_DIR` with that path.

```text
ft database backup BACKUP_DIR --testing
```

For example, from a writable directory outside those roots, run

```bash
ft database backup ./metadata-backup --testing
```

The command writes to `./metadata-backup/`. Keep any existing backups intact and choose another name if this path already exists.

### What files are created?

A completed backup has the following main structure:

```text
metadata-backup/
├── registry.sqlite3
├── configuration/
└── manifest.json
```

Each part serves a different purpose.

<a id="registrydump"></a>

### `registry.sqlite3`

Forge uses SQLite’s online backup API to copy the testing registry. The copy must have current migrations and a valid testing identity and pass integrity and foreign key checks. The command records the file digest in a version 2 manifest alongside configuration checksums and the artifact reference audit.

### `configuration/`

The snapshot preserves the managed TOML files associated with the registry. Review them before use. Restoring a registry leaves your active configuration in place.

### `manifest.json`

This records information about the completed backup, including SHA-256 checksums used to verify its files.

Before restoring, FinThesis checks the completed backup and relevant configuration checksums.

<a id="postgresql-backup-utility"></a>

### Before you start

Run `ft database status --testing` and check the workspace with [Doctor](../reference/cli/maintenance.md#ft-doctor). Backup and restore operate on testing only. Allow enough space for a complete database copy and the managed configuration snapshot. The snapshot accepts up to 10,000 TOML files and 64 MiB total.

### Does backup modify the source database?

Backup reads the source registry and writes a new set of files. It leaves the source schema and database in place.

### What happens if backup is interrupted?

Treat a partial directory as incomplete. Review the operation result and retained files, then use a new destination for a clean retry.

---

<a id="backing-up-the-complete-marketforge-workspace"></a>

### Backing Up the Complete FinThesis Workspace

A SQLite record points to a file on disk. Follow a [registered publication](../concepts/data-model.mdx) from its registry entry to its primary-file records and the corresponding Parquet paths. Restoring the registry restores those references. To query the events again, restore the files at the matching paths. The same rule applies to managed raw copies.

### What should be preserved?

For a complete recovery strategy, consider the following components:

| Component | Why it matters |
|---|---|
| SQLite backup | Preserves registered identities and metadata. |
| Managed raw archives | Preserves original acquired or imported data. |
| Normalized datasets | Preserves canonical processing outputs. |
| Merged datasets | Preserves completed merge outputs. |
| Publication manifests | Preserves publication structure and processing evidence. |
| Run receipts | Preserves operation and recovery information. |
| Managed configuration | Preserves the settings and recipes used to operate FinThesis. |

The appropriate backup strategy depends on the value of your data and whether the original sources can be obtained again.

For example, some public exchange archives may still be downloadable later.

However, purchased recordings or privately collected data may not be replaceable.

**Do not assume that every historical source will remain available indefinitely.**

Keep independent copies of data that would be difficult or impossible to obtain again.

### Keep metadata and files consistent

Ideally, a recovery set should contain registry information and filesystem artifacts representing a consistent application state.

For example, the restored registry should not refer to dataset files that were created later but were never included in the filesystem backup.

Similarly, copied dataset files should retain their associated manifests and verification information.

The current `ft database backup` command audits representative artifact references, but it is not a complete snapshot of the entire FinThesis filesystem.

A full workspace recovery procedure must account for the external files separately.

---

## Database Restore

### Restore a Database Backup

The restore command has this form:

```text
ft database restore BACKUP_DIR \
    --testing \
    --destination NAME \
    --disposable-testing
```

For example, after creating and verifying a backup at `./metadata-backup`, a restore invocation could be:

```bash
ft database restore ./metadata-backup \
    --testing \
    --destination finthesis_restore_a1b2c3d4 \
    --disposable-testing
```

The destination name is illustrative.

Choose a fresh, unused name that follows the required format.

### Requirements

The restore operation requires:

- A completed FinThesis database backup.
- A correctly configured source testing database.
- Write access to the selected registry directory.
- A fresh disposable destination name. Forge rejects an existing SQLite file or matching journal, WAL or shared memory sidecar.

Restore validates the archive and configuration checksums, then copies the archive into staging under `data/database/`. It verifies the original registry UUID against the manifest and assigns the copy a new UUID. Successful publication creates `NAME.sqlite3` in that directory. The active testing registry and managed configuration stay in place.

### How are destination names restricted?

Restore destinations must follow this pattern:

```text
finthesis_restore_<hex>
```

The suffix must contain between 8 and 32 lowercase hexadecimal characters.

For example:

```text
finthesis_restore_a1b2c3d4
```

is structurally valid.

A destination outside the accepted naming scheme is rejected.

This restriction helps distinguish disposable restore targets from ordinary application databases.

### What does `--disposable-testing` mean?

The flag explicitly confirms that the restore destination is intended to be a disposable testing database.

It is required by the current restore command.

The flag does not make restoration a dry run.

FinThesis actually creates and restores the new SQLite database when the operation succeeds.

---
