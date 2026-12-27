# Historical normalization

> Still used. It will be replaced by Data sources: do not build new features on it.

Forge prepares production schema-v4 JSON from completed managed raw copies,
executes submitted JSON through the managed Rust binary, and registers verified
committed output in the SQLite registry. Preparation,
execution, publication and database registration have separate outcomes.

```sh
ft engine build normalize
ft normalize prepare NAME --testing
ft normalize run data/runs/PREPARE_ID/normalize-batch.json --testing
ft normalize execute NAME --testing
ft normalize register /absolute/committed/dataset --testing
```

Preparation resolves specifications for the requested managed copies. A dry run
only inspects local records. When network access is allowed, preparation can
fetch missing catalogue metadata. Set `FINTHESIS_OFFLINE=1` for offline work. Output is
`data/runs/<prepare-id>/{normalize-batch.json,prepare-report.json}`. Instrument IDs
come from persisted `historical.instrument_authority` mappings, separate from
catalogue row IDs. Local historical specifications and profile fingerprints come
from immutable registration bindings. Conflicting/missing metadata blocks handoff.
Preparation can enrich exchange downloads with versioned inferred specifications
and persist catalogue and archive family membership. Each selection retains its
concrete instruments or explicit family population. An inference records an
operational assumption about the past.
Rust-supported family references in submitted JSON remain unchanged.

`execution.py` retains exact submitted bytes and snapshots effective configuration,
profiles and executable. It never reconstructs recipes or rewrites user edits.
Rust validates each submission before execution and checks the raw files against
the fingerprints pinned in the selected registry. It owns normalization,
reconciliation, resource accounting, the optional monitor and publication.
Configuration remains `data/.config/engine/normalize.toml`.

`evidence.py` binds each Engine registration result to the submitted batch and
job. `datasets.py` associates its file metadata with registry identities and
writes all eligible files in a short, idempotent transaction. The Engine supplies
the checksums, timestamps, file summaries and contributing tasks. Successful
jobs from a partially failed batch register only with `--allow-partial`.

If a publication committed before an interruption, use
`ft normalize register /path/to/execution-intent.json --testing` with the original
environment. The current managed Rust verifier checks the retained files and
raw inputs. Forge retries registration without repeating normalization. The
execution report distinguishes verification, SQLite commit and receipt persistence.

See the [command reference](../../../docs/content/reference/cli/normalize.md) and
[normalization workflow](../../../docs/content/workflows/normalization/index.md).

Preparation orders sources by their registered UTC coverage start and exclusive
end within each stream. Sources with equal coverage use registered provider and
object identity, including the numeric part in Bitget trade object keys. Rust
derives source priority from the resulting job position. Missing, reversed, or
internally conflicting coverage for a registered source blocks preparation.
Declared overlaps alone can be legitimate, and Rust applies its reconciliation
policy to observed event boundaries and native depth sequences.

Family selections enumerate each archive's observed symbols. The preparation
report records the registry population, observed and selected populations, and
any unsupported identities. An observed symbol with missing applicable
specifications blocks the archive. A mixed member can bind multiple concrete
instruments by sharing its member name across those instruments.

Native Bitget snapshot workbooks are classified in the registry and decoded by
the snapshot-only Bitget depth profiles. Rust's schema-v4 feed override selects
Gate.io depth variants. Bybit and OKX mixed depth archives are decoded by their
profiles' native record types and may lack a separate acquisition feed label.
