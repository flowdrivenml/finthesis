# Browse raw data

Storage is the catalogue of locally managed raw copies. Use it after [historical acquisition](acquisition/historical-data.md) to find raw files by instrument, check their state and assess nominal archive coverage. For canonical or merged Parquet, use [Datasets](inspection/datasets.md).

In [Studio](studio.md#inspect-local-settings-and-storage), select **Storage** for verification, reconciliation and cleanup. **Datasets** also lists raw recordings under **Raw**, apart from the normalized and merged publications. Verify the raw copy from Storage.

## Review changes in Studio

Open **Storage → Bulk actions, saved plans and publication maintenance**. For verification or reconciliation, select up to 200 IDs and confirm the registry and intended updates. A cleanup review can cover up to 1,000 targets. Reopen a saved plan to inspect its exact targets before confirming. Recheck availability if any recording or publication changed since review.

Review duplicates and supersession separately from deletion. Deleting a publication targets its files. The browser restricts exact publication deletion to Testing. Preserve required data and evidence before confirming a destructive operation.

## Find a copy and check its coverage

Use the registry that managed the data. These commands read production; add `--testing` for testing. Replace `LOCAL_ID` with an ID returned by the list command.

```bash
ft storage list --exchange bybit --instrument BTCUSDT --wide
ft storage show LOCAL_ID
ft storage coverage --exchange bybit --instrument BTCUSDT --data-type trades --gaps
```

Review the copy state and path before inspecting the raw file. Coverage uses nominal archive intervals. Use [time and coverage](../concepts/time.mdx) to interpret gaps and distinguish nominal availability from observed events.

Use the [Storage CLI reference](../reference/cli/storage.md) for filters and verification. If bytes are missing or the acquisition was interrupted, use [acquisition recovery](acquisition/managing-acquisitions.md#recover-partial-or-failed-runs). Once the required raw data is available, continue to [Normalization](normalization/index.md).
