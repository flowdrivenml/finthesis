# Studio architecture and verification

[FinThesis Studio](../workflows/studio.md) serves the built React application and local API from the installed Python environment. The browser requests operations from Forge. Rust processes the historical data. Existing project descriptors, SQLite identities, retained execution evidence and Parquet contracts remain authoritative.

## Follow a request

1. `ft studio` selects a checkout and registry environment. `forge/studio/server.py` owns the loopback socket. `session.py` exchanges a private local form for an authenticated browser session.
2. The Vite application under `studio/src/` uses typed requests and TanStack Query. Keep registry, selection and project identities in the relevant query keys. Use decimal strings for nanosecond times, IDs and values that could lose precision as JavaScript numbers.
3. `forge/studio/datasets.py` reopens the selected inventory entry. A stream lookup checks membership before applying the half-open interval. A bounded preview limits the physical input separately from the returned rows.
4. `forge/studio/research.py` resolves the project and template, prepares a digest for review and checks the selection again on confirmation. The generated notebook reopens the inputs through `forge.lab.handoff`. Creating a notebook and starting its editor are separate operations.
5. The managed editor owns the live Python state. Reuse an existing matching session and stop only processes started by the relevant owner. Keep redirect files, raw tokens and private settings out of API responses and access logs.

## Workspace parity

Compare `forge/tui/navigation.py`, `forge/tui/actions.py` and the `Commands` provider in `forge/tui/app.py` with the [terminal action inventory](forge-tui.md#supported-actions). Use the final column as a manual verification checklist with disposable fixtures.

| Terminal capability and service | Studio control and limits | Side effects and verification case |
| --- | --- | --- |
| Overview, dashboard and registry status | Overview. Start a separate `ft studio --testing` session to switch environments. | Reads counts and recent history. Check two registries with overlapping numeric IDs. |
| Navigation, palette, filters and selection baskets | Sidebar and command palette. Use terminal baskets for multi-record workflow inputs. | Client state. Navigate away and back and verify the project and stream. |
| Pipeline validation, planning, run, resume and status via the pipeline controller | Workflows → Pipeline and Runs. Use CLI for detailed pipeline status. | A run can contact providers and write files. Stop after preparation and inspect evidence before resuming. |
| Acquisition library, source discovery, validate, plan, map and download | Workflows → Acquisition. Use the local editor for private settings. | Mapping updates discovery. Download registers bytes. Verify that changing the recipe invalidates a review. |
| Raw import and registration services | Workflows → Import and Registration for managed declarations and recordings. Use the terminal for custom roots and inspection. | Import preserves bytes. Registration writes evidence. Change a source after planning and check the rejection. |
| Normalization profile sample, inspect, validate, add and register | Workflows → Normalize for profile discovery, draft editing, validation and installation. Use `ft normalize profiles sample` for sampling. | Add and register publish profiles. Reject a sample with incompatible fields. |
| Normalization preparation, execution and registration | Workflows → Normalize. Use the CLI for standalone execution of a prepared batch. | Engine writes normalized files. Verify a missing registration separately from execution. |
| Merge preparation, execution and registration | Workflows → Merge. Use terminal source selection for precise baskets. | Check ordered input identities and re-open the committed publication after registration. |
| Conversion and converter configuration | Workflows → Convert and Configuration. Bind a merged publication ID or upstream recipe. Use terminal forms to select exact reference streams. | Engine creates indexed output. Check output reference and target currency. |
| Recipe drafts and editor sessions | Workflows for bounded managed TOML. Use the terminal for Neovim sessions and sensitive or oversized files. | Save writes a recipe. Change a draft on disk and verify a stale save is blocked. |
| Dataset search, show, lineage, streams, partitions and coverage | Datasets → Raw, Normalized, Merged and Converted. Inventory filters apply to a page. | Reads recorded evidence. Check requested bounds independently of observed endpoints. |
| Schema, head, verify, migrate-registration and refresh-summary | Datasets → Schema, Preview and Integrity. Registration migration applies across the registry. Use the CLI for direct file commands. | Sampling reads Parquet. Check a single nanosecond and verify exact decimals. Migration and refresh can write metadata. |
| Storage browse, coverage, verify, reconcile, prune and delete | Storage. Use the CLI for saved cleanup plans and bulk operations. | Verification can update state. Change a target after preview and check rejection before any removal. |
| Markets list, show, sync and refresh | Markets for stored inventory and reviewed provider requests. Use the CLI for multiple scopes. | Stored observations are separate from network requests. Inspect a fixture with missing observations. |
| Ranking policies and snapshots | Markets for published rankings and standard policies. Use terminal tools for policy edits, validation, builds, updates and deletion. | Update can contact providers. Recheck deletion eligibility against a changed dependency. |
| Exchange, instrument and specification declarations | Catalogue for stored entities, specification history and reviewed declarations. Use the CLI for local files. | Inspect reads metadata. Test duplicate declarations and conflicting effective dates before any write. |
| Retained, indexed and owned runs | Runs for indexed evidence and active operations. Use terminal tools for unindexed retained directories. | Read reports, logs and diagnostics. Cancel owned work and check cleanup before another operation starts. |
| Legacy indexing, reconciliation and run maintenance | Use the terminal palette or [maintenance CLI](../maintenance/publications.md). | Saved plans and receipts can change indexed history. Reject a changed plan. |
| Projects, notebook creation, templates and reviewed selections | Projects, Notebooks and Use in Research. Use CLI for template imports. | Check both editors, stale inputs, duplicate destinations and a failed launch after creation. |
| Snapshot and study history, trials, registered results and comparison | Studies and Results for bounded, read-only inspection. Use [research commands](../research/studies.md) and Python for registration and optimization. | Check local history independently of registry results. Confirm a missing snapshot stays unavailable. |
| Application settings and Engine runtime configuration | Configuration for single-field reviews. Use terminal drafts for multi-field edits, paths and integrity controls. | Compare inherited defaults with one explicit override. Check the original file after a rejected edit. |
| Research replay and Engine runtime | Use `ft research replay` and `ft engine runtime` in the terminal. | Exercise a synthetic workload and verify its receipt. |
| Engine status and builds | Diagnostics for status, `ft engine build` for installation. | Check inventory before and after a managed build. A dry run must preserve the executable. |
| Database status, migrate, backup and restore | Diagnostics and Storage for testing backups. Use CLI for migrations and restore. | Verify UUID and migration checksums. Restore only to a new disposable destination. |
| Initialization, doctor, registry settings and environment switch | Diagnostics and `ft studio doctor`. Use `ft init` explicitly and relaunch for another registry. | Ordinary checks leave notebooks idle. Verify that only an explicit smoke test starts a disposable kernel. |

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

Follow the [Studio client checks](https://github.com/flowdrivenml/finthesis/blob/main/studio/README.md) to regenerate the OpenAPI types and run `npm run test:browser`. The browser test requires both managed editors and the installed FinThesis Research kernel. It exercises opening a notebook without evaluating cells. Run `ft studio doctor --smoke-test` separately to execute disposable probes.

For installed checks, use a disposable checkout, start `ft studio --testing` and work through the [synthetic example](../workflows/studio.md#select-one-interval). Inspect the preview and notebook output in both themes. Reopen the selection, change a bound and compare the results. Separately test stopping a managed session while a separately launched server remains available.
