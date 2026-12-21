# Register and normalize manually supplied data

Raw registration copies and verifies bytes; it does not normalize them. Profiles describe interpretation, registration recipes declare source/provenance and reference existing catalogue metadata, normalization recipes select registered inputs, and prepared JSON is the exact Rust workload contract. Normalization runtime policy lives in `data/.config/engine/normalize.toml`.

## Synthetic shared-instrument example

Use the [synthetic trade and depth bundle](../../examples/catalogue/index.md) for complete source files, catalogue declarations and executable commands. Its fictional venue has an independent profile namespace.

## Ownership, history and recovery

Provider/recorder and product/feed are distinct from trading venue. Registration never substitutes `external` for a venue, fabricates a URL/discovery membership, refreshes current market metadata or supplies missing historical specifications. Coverage declarations are separate from observed timestamp bounds and continuity. An interval crossing a specification change cannot silently select one version. Unsupported classes/venues/layouts remain blockers.

The SQLite registry separates source provenance (`historical_raw_sources`) from source-object identity (`historical_raw_objects`). A managed file revision in `historical_local_archives` can have more than one interpretation. The registry links each revision to its interpretation through `historical_raw_bindings` and `historical_raw_interpretations`. Keep both the physical copy and the binding used for an earlier run when reviewing its inputs.

The [SQLite baseline](https://github.com/flowdrivenml/finthesis/blob/main/forge/shared/database/sql/core/0001_baseline.sql) exposes compatibility views for remote and external archives. The [earlier registry model](https://github.com/flowdrivenml/finthesis/blob/ddceaea9/docs/content/workflows/acquisition/forge.md) describes the previous PostgreSQL migration and legacy identity map. Use the [current registry instructions](../../getting-started/installation.md#select-a-sqlite-registry) for a new workspace.

Planning freezes submitted declarations and bounded inventory in an operation-owned directory, with no copies/profile installation/registration rows. Run independently freezes and revalidates its own inventory; it does not silently apply a previously edited plan artifact. Copying uses bounded buffers and before/after source stability evidence. Registration never adopts originals in place or moves/deletes them. Recoverable copy reservations retain intended destinations/checksums before publication. Retries reuse unchanged verified bytes; changed bytes produce revisions. New bindings can reuse the same physical copy, retaining old downstream interpretation evidence.

The register workflow checks catalogue identity, historical applicability, and the installed profile before publishing any managed copies. Use the legacy raw-only import when interpretation is incomplete. A run retains submitted recipe, intent, copy receipts and outcome under `data/runs/register-*`; retry the same recipe to recover. Environment provenance remains `testing`, with no production fallback.

For all command syntax, execution receipts, automatic dataset registration, Degraded integrity, partial sessions and registration-only recovery, see the [Forge command reference](../../reference/cli/forge.md).
