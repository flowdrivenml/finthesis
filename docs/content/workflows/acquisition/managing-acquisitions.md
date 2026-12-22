# Managing acquisitions

Use the [acquisition guide](historical-data.md) for the first run. This page covers discovery freshness, managed copies, and recovery.

The commands use the recipe `my_acquisition` from that guide and the production registry. Add `--testing` to every command if you ran the recipe in testing.

## Discovery cache and refresh

A completed scan is fresh for six hours when its source scope, covering interval, and adapter version match. A successful empty scan is cacheable. Unsupported requests and partial or failed scans do not provide reusable completed coverage.

```bash
ft acquisition map my_acquisition --refresh
ft acquisition plan my_acquisition --cache-only --verify-local --limit 20
```

A successful refresh supersedes overlapping completed discovery for that selection. A failed refresh leaves previous completed discovery intact. Refresh updates discovery evidence. Download can still reuse matching verified bytes.

The optional cache-only plan reads fresh completed scans from the selected registry. Unresolved requests need discovery. The archive list is a bounded sample (default 100, range 1–10000). With `--verify-local`, planning checks size and SHA-256 on eligible local copies in that sample without updating the registry. Use mapping to discover current upstream availability.

## Archive identity and managed copies

An archive's source identity includes its provider-native object key and revision evidence. Download URLs can expire or change independently of that identity. A changed upstream revision gets a separate managed copy. Changes that the provider exposes without distinct revision evidence may go undetected.

Download verifies matching completed local files by size and SHA-256 before reuse. If a matching copy is missing or corrupt, the registry records that condition. A needed download can renew an expired or missing source location. Forge checks supported container integrity and publishes verified bytes as immutable managed raw files, then finalizes their local archive registration.

Use [Browse raw data](../storage.md) to inspect managed copies and nominal coverage.

## Inspect runs and reports

```bash
ft runs list --operation acquisition --limit 10
ft runs show RUN_ID
ft runs report RUN_ID
ft runs logs RUN_ID --limit 50
```

Use the run ID from the acquisition result. The execution index provides searchable status. The report and recorded events contain detailed request and file outcomes. The download byte total covers measured completed transfers. Failed or interrupted transfers can consume additional bandwidth. The report path points into the configured data root's `runs/` directory. The event log is a bounded read of retained events. See [execution history and retained evidence](../../reference/cli/runs.md).

## Recover partial or failed runs

1. Read the report and events. Identify unsupported requests, successful empty searches, discovery failures and file failures separately. A partial run can leave completed copies available for reuse. A hard termination can leave a reservation without a final report.
2. Correct unsupported scopes in the recipe. For rate or network errors, let the provider cooldown expire before retrying. Forge uses bounded retries and honors cooldowns. Add `--requests-per-second 0.5` to lower pacing when appropriate. Provider budgets still apply.
3. Verify a suspect local copy, or reconcile an interrupted publication when a local archive ID is available.
4. Rerun `ft acquisition download my_acquisition` to reuse verified files and retrieve outstanding archives. An incomplete HTTP transfer starts again from the beginning.

```bash
ft storage verify --archive LOCAL_ID
ft storage reconcile --archive LOCAL_ID
```

Verification reads local bytes and can update registry state. Reconciliation uses durable size and hash evidence to recover an eligible reservation, publish a verified temporary file, or finalize registration. Both are local maintenance operations. Partials without sufficient evidence remain unverified.

## Cleanup

Use the [storage cleanup reference](../../reference/cli/storage.md#understand-cleanup-safety) to preview failed attempts with `storage prune` or managed copies with `storage delete`. Apply cleanup only after reviewing the selected targets and any dependencies. See the [Forge workflow](forge.md) for dataset build and registration recovery.
