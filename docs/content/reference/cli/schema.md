# Canonical schema commands

Commands below follow `ft schema`. They manage user-defined canonical event schemas, custom normalization profiles, registered user recordings and custom canonical publications. Start with [Canonical event schemas](../../concepts/canonical-schemas.md) and the [custom schema tutorial](../../workflows/custom-canonical.md).

For registry-backed commands choose `--testing` or `--production` (the default) after the action, like other Forge commands. Schema, profile and validation commands read local files and call the managed Engine binary; they do not open SQLite.

## Synopsis and arguments

| Command | Arguments and options | SQLite | Main effect |
| --- | --- | --- | --- |
| `list` | `[--custom \| --builtin]` | No | List built-in descriptors and installed user schemas with fingerprints. |
| `show` | `REFERENCE` | No | Show a schema definition; built-ins are read-only. |
| `new` | `SCHEMA_ID [--version N] [--output FILE]` | No | Write a starting schema TOML template. |
| `validate` | `--file TOML` | No | Validate a schema with the Rust Engine and print its fingerprint and columns. |
| `register` | `--file TOML` | Yes | Validate and install one schema version, conflict-safe and idempotent. |
| `versions` | `SCHEMA_ID` | No | List installed versions of one schema. |
| `inspect` | `REFERENCE` | No | Show fingerprint, definition path and physical Arrow columns. |
| `export` | `REFERENCE [--output FILE]` | No | Export an installed schema as TOML. |
| `duplicate` | `REFERENCE NEW_ID --version N [--output FILE]` | No | Derive and validate a new schema document. |
| `profile list` | None | No | List installed custom normalization profiles. |
| `profile show` | `PROFILE_ID` | No | Show one custom profile definition. |
| `profile new` | `PROFILE_ID [--output FILE]` | No | Write a starting custom profile template. |
| `profile validate` | `--file TOML` | No | Compile the profile against its installed schema and print its fingerprint. |
| `profile register` | `--file TOML` | No | Validate and install a custom profile, conflict-safe. |
| `recording list` | None | Yes | List registered user recordings. |
| `recording inspect` | `--file PATH --format csv\|jsonl [--container C] [--member M] [--header\|--no-header] [--delimiter D]` | No | Ask the Engine for the full-stream digest, size and structure sample without registering. |
| `recording register` | `--file PATH --instrument ID --format csv\|jsonl [--container C] [--member M] [--header\|--no-header] [--delimiter D] [--description TEXT]` | Yes | Register a recording under its immutable interpretation identity. |
| `normalize prepare` | `--profile ID --recording ID [--job-id N] [--dataset-id N] [--dataset-name NAME] [--namespace NS] [--stream-id ID] --save FILE` | Yes | Compile and pin a job; identities are allocated when omitted. |
| `normalize execute` | `--plan FILE` | Yes | Execute a prepared job, verify once and register its publication. |
| `normalize run` | Same as `prepare` without `--save` | Yes | Prepare and execute in one step. |
| `normalize recover` | `--plan FILE` | Yes | Register a committed directory from retained Engine evidence without renormalizing. |
| `merge prepare` | `--dataset ID ... [--job-id N] [--dataset-id N] [--dataset-name NAME] [--namespace NS] --save FILE` | Yes | Compile a homogeneous merge over compatible publications. |
| `merge execute` | `--plan FILE` | Yes | Execute a prepared merge, verify and register it with lineage. |
| `merge run` | Same as `merge prepare` without `--save` | Yes | Prepare and execute a merge in one step. |
| `merge recover` | `--plan FILE` | Yes | Register a committed merge from retained Engine evidence. |
| `datasets` | `[--schema ID] [--schema-version N] [--fingerprint SHA256] [--instrument ID] [--exchange CODE] [--profile ID] [--operation normalize\|merge] [--start T] [--end T] [--lineage]` | Yes | List registered custom canonical publications with optional filters and merge lineage. |

`REFERENCE` is `<id>` (newest installed version) or `<id>@<version>`. Built-in schemas `trade` and `l2_level_update` are read-only and cannot be exported or overwritten.

## Examples

```bash
ft schema new funding_rate --output funding_rate.toml
ft schema validate --file funding_rate.toml
ft schema register --file funding_rate.toml --testing
ft --json schema list
ft schema inspect funding_rate@1

ft schema profile new bybit.perpetual.linear.funding_rate --output profile.toml
ft schema profile validate --file profile.toml
ft schema profile register --file profile.toml

ft schema recording inspect --file data/raw/recordings/funding.csv --format csv --header
ft schema recording register --file data/raw/recordings/funding.csv \
  --instrument 1 --format csv --header --testing
ft schema normalize run --profile bybit.perpetual.linear.funding_rate \
  --recording 1 --testing
ft schema merge run --dataset 1 --dataset 2 --testing
ft --json schema datasets --schema funding_rate --operation merge --lineage --testing
```

A recording's identity covers storage root, relative path, content digest, exchange, instrument, format, container, member, header and delimiter. Repeating an identical registration is idempotent; a different instrument or interpretation creates a distinct recording. Merge requires identical schema fingerprints and deterministic chronological ordering.

`--json` prints structured results. Invalid schema validation returns exit code 1 with an `issues` array of `{code, field, message}`; other failures return exit code 2.

`FINTHESIS_ENGINE_BINARY` may point at a compiled `finthesis-normalize` instead of the managed installation under `.bin`.
