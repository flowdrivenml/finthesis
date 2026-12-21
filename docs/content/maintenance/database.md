# Manage database backups and restores

Use the workspace registry and its retained artifacts together when preparing or exercising a recovery.

## Back up and restore the registry

### Create a Database Backup

FinThesis provides:

```text
mf database backup BACKUP_DIR --testing
```

`BACKUP_DIR` is the destination directory for the new backup.

For example:

```bash
mf database backup ./metadata-backup --testing
```

This creates a backup under:

```text
./metadata-backup/
```

The destination must be a new directory.

Choose a location outside FinThesis's managed configuration, raw-data, and dataset roots.

Do not use an existing directory containing unrelated files.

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

This contains a snapshot of the managed TOML configuration files included in the backup.

It helps preserve the configuration associated with the backed-up registry state.

However, restoring the database does not automatically activate these configuration files.

They remain available for deliberate review.

### `manifest.json`

This records information about the completed backup, including SHA-256 checksums used to verify its files.

Before restoring, FinThesis checks the completed backup and relevant configuration checksums.

<a id="postgresql-backup-utility"></a>

### Before you start

Run `mf database status --testing` and check the workspace with [Doctor](../reference/cli/maintenance.md#mf-doctor). Backup and restore operate on testing only. Allow enough space for a complete database copy and the managed configuration snapshot. The snapshot accepts up to 10,000 TOML files and 64 MiB total.

### Does backup modify the source database?

The backup operation reads the registry and writes backup files to the selected destination.

It does not perform a schema migration or replace the source database.

However, it creates real filesystem artifacts, so the destination must be chosen carefully.

### What happens if backup is interrupted?

An interrupted backup may leave an incomplete destination directory.

Do not treat that directory as a successful backup.

Review the operation result and the retained files.

For a clean retry, use a new destination rather than assuming an incomplete directory can safely be overwritten.

---

<a id="backing-up-the-complete-marketforge-workspace"></a>

### Backing Up the Complete FinThesis Workspace

A database backup protects the registry.

However, a complete FinThesis recovery may also require its managed filesystem artifacts.

This matters because the registry contains references to files that exist outside SQLite.

For example:

```text
SQLite Registry
        |
        v
Registered Dataset
        |
        v
Filesystem Path
        |
        v
Canonical Parquet File
```

If the Parquet file is missing, restoring the registry record alone does not recreate the dataset.

Similarly, restoring a raw archive registration does not recreate the archive bytes.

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

The current `mf database backup` command audits representative artifact references, but it is not a complete snapshot of the entire FinThesis filesystem.

A full workspace recovery procedure must account for the external files separately.

---

## Database Restore

### Restore a Database Backup

The restore command has this form:

```text
mf database restore BACKUP_DIR \
    --testing \
    --destination NAME \
    --disposable-testing
```

For example, after creating and verifying a backup at `./metadata-backup`, a restore invocation could be:

```bash
mf database restore ./metadata-backup \
    --testing \
    --destination marketforge_restore_a1b2c3d4 \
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
marketforge_restore_<hex>
```

The suffix must contain between 8 and 32 lowercase hexadecimal characters.

For example:

```text
marketforge_restore_a1b2c3d4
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
