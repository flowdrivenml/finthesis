# Historical metadata resolution

A current market catalogue describes what the provider reports today. Normalization needs a specification that applies to the **whole interval of each archive**. A successful catalogue synchronization alone cannot establish that.

For a retained Bybit Quick Start run in production, inspect the selected registry and request a scoped refresh if needed.

```bash
ft database status --production
ft init --exchange bybit --market linear --symbol BTCUSDT --missing --production
```

Use the same registry as the original acquisition. For testing runs, replace `--production` with `--testing` in both commands. If the registry has pending migrations, follow the [database upgrade procedure](../maintenance/database.md) first.

## Choosing the scope

| Request | Work in the historical metadata stage |
| --- | --- |
| `ft init` | Explicitly enrich the full catalogue and retained exchange archives. Full initialization also collects market observations and publishes the standard rankings. |
| `ft init --exchange bybit --market linear` | Resolve identities and dependencies for complete local exchange archives in the selected market. |
| Add `--symbol BTCUSDT` | Limit the archive lookup to this native identifier. Repeat the flag to select additional identifiers. It requires both exchange and market. |
| Add `--missing` | Reuse a certified catalogue scope up to 24 hours old. Still check historical evidence for new local copies. |
| Workflow preparation | Resolve the selected complete exchange archive IDs in the active storage root. External recordings retain their [registration bindings](../reference/registration.md). |

A public endpoint may return a whole market. During collection, Forge reuses one verified SQLite connection per worker, with at most three workers. Scope status and final publication use short writes. No write transaction spans a provider request. The historical stage only projects the selected identities and the dependencies it needs. For example, an expired BTC contract with missing fields may require a compatible reference in the same family. A family archive requires evidence of its actual members. The current roster alone cannot establish that population.

## Evidence selection

1. Check registry identity, purpose and storage root. Resolve the requested exchange, instrument type, market and native identity. Time filters select overlapping archives. Each selected archive retains its full declared interval.
2. Prefer verified evidence, then explicit historical declarations. Conflicting explicit specifications at the same priority block resolution. A new provider observation cannot settle such a conflict.
3. When policy permits inference, retain the source observation, policy version, economic fields and assumed applicability. A reference contract can supply compatible missing fields only. An inference never establishes historical verification.
4. Reuse an existing applicable revision when its source facts still match. Changed evidence gets a separate revision. A family discovery also has to match the local copy ID, input digest, compiled profile fingerprint and policy version.
5. Check every selected archive against persisted evidence. A successful repeat records a fresh enrichment report even if no specification was added. Check `normalization_readiness` and `blockers` before treating inputs as ready.

The SQLite migration `0002_metadata_scope.sql` adds lookup indexes. It preserves the registry UUID, historical instrument namespace, existing fingerprints and immutable rows. See [compatibility](compatibility.md) and [instrument specifications](../workflows/catalogue/specifications.md).

## Reproduce the local measurement

Run the following command from a development checkout. The script creates a temporary testing registry with 16,139 unrelated instruments and one Bybit linear perpetual, BTCUSDT. Six synthetic archive records cover trades and Level 2 updates on October 27–29, 2026 UTC. It measures the enrichment service only. It never downloads data, opens an exchange connection or runs normalization.

```bash
forge/.venv/bin/python scripts/benchmark_metadata.py --explain
```

The first call starts with catalogue observations and no historical specifications. The second uses the same registry. `--explain` prints SQLite query plans after timing. Use `--full` for intentional registry-wide enrichment. To reproduce the earlier behavior with the same fixture, extract the former Python package to a new temporary directory and run the current script against it.

```bash
baseline=$(mktemp -d)
git archive fa79c79e forge | tar -xf - -C "$baseline"
PYTHONPATH="$baseline" forge/.venv/bin/python scripts/benchmark_metadata.py --full
```

These measurements are medians of three independent runs per version on Linux x86-64, AMD Ryzen 9 9950X, Python 3.13.12 and SQLite 3.51.1. The earlier scoped initializer called the full-registry service. The new measurement selects the Bybit linear market **without** an explicit symbol filter. All runs used the same six archive records. Setup, migrations, provider synchronization, the CLI and Engine execution are outside the measured interval.

| Metric | Earlier first | Scoped first | Earlier repeat | Scoped repeat |
| --- | ---: | ---: | ---: | ---: |
| Catalogue instruments examined | 16,140 | 1 | 16,140 | 1 |
| Catalogue-inferred specifications resolved | 16,140 | 1 | 16,140 | 1 |
| Instrument families | 868 | 0 | 868 | 0 |
| Archives examined and eligible | 6 | 6 | 6 | 6 |
| Specification evidence rows read | 16,140 | 1 | 32,280 | 1 |
| SQL read statements | 8 | 5 | 8 | 4 |
| SQL write statements | 71 | 2 | 71 | 1 |
| SQLite rows changed | 17,877 | 2 | 1 | 1 |
| Provider requests | 0 | 0 | 0 | 0 |
| Elapsed time in milliseconds | 5,190 | 5.3 | 5,865.1 | 2.8 |
| Peak traced Python allocations in bytes | 165,340,228 | 59,758 | 264,156,566 | 39,168 |

The script counts application SQL statements, excluding transaction control. SQLite reports actual row changes separately. Peak allocations come from `tracemalloc`, which adds measurement overhead and excludes native SQLite memory. These timings describe this fixture only. Every run retained the same BTCUSDT evidence fingerprint, `eaf107a232740d0cadb950093f4791214aa62b129f24d181c6f25c086a7fafad`.

## Inspect the query plans

The measured plans used `metadata_remote_scope` for exchange and market, with the native identifier as a third lookup key when supplied. `local_archives_remote_idx` joined the local copies. Exact local IDs used `local_archives_status_idx` with the row ID. Concrete instruments used the unique exchange, type, market and symbol index. Family lookup used symbol ranges and `metadata_native_family`, then checked each candidate's latest observation. Specification resolution used `specification_evidence_resolution` with namespace and instrument ID.

The small scans of `json_each` iterate the requested keys. Check the registry tables separately when reviewing a plan. The [integration tests](https://github.com/flowdrivenml/finthesis/blob/main/forge/tests/integration/historical/test_metadata_scope.py) also exercise 16,139 unrelated archive records, conflicting declarations, changed specifications and profile-specific family discovery.
