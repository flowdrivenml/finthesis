# Pipeline commands

Use `ft pipeline list --sort name --order desc` to browse managed recipes by name in reverse order. See [collection sorting](sorting.md).

Apply one historical recipe through acquisition, normalization, merge, and optional conversion. Plan and validate before starting. Use the [pipeline workflow](../../workflows/pipeline.md) for acquisition and reconciliation prerequisites and the [recipe contract](../configuration/pipeline.md) for accepted settings.

## Synopsis and arguments

### `ft pipeline validate`

```text
ft pipeline validate [-h] NAME
```

| Argument or option | Parser contract |
| --- | --- |
| `NAME` | Required. |

### `ft pipeline plan`

```text
ft pipeline plan [-h] [--testing | --production] NAME
```

| Argument or option | Parser contract |
| --- | --- |
| `NAME` | Required. |
| `--testing`, `--production` | Mutually exclusive. Defaults to production. |

### `ft pipeline run`

```text
ft pipeline run [-h] [--testing | --production]
                [--stop-after {normalize.prepare}] [--tui]
                NAME
```

| Argument or option | Parser contract |
| --- | --- |
| `NAME` | Required. |
| `--testing`, `--production` | Mutually exclusive. Defaults to production. |
| `--stop-after` | Optional. Accepted `normalize.prepare`. |
| `--tui` | Show the [native execution monitor](engine.md#native-execution-monitor). Requires an interactive terminal. Incompatible with `--stop-after` and `--json`. |

### `ft pipeline resume`

```text
ft pipeline resume [-h] [--testing | --production] [--tui] RUN_ID
```

| Argument or option | Parser contract |
| --- | --- |
| `RUN_ID` | Required. |
| `--testing`, `--production` | Mutually exclusive. Defaults to production. |
| `--tui` | Request the monitor for remaining Engine work on this resume. Requires an interactive terminal. Incompatible with `--json`. |

### `ft pipeline status`

```text
ft pipeline status [-h] RUN_ID
```

| Argument or option | Parser contract |
| --- | --- |
| `RUN_ID` | Required. |

## Results and effects

- `validate` resolves the managed recipe and returns `schema_version: 1`, `kind: "historical_pipeline_validation"`, `state: "valid"`, the source path and normalized recipe.
- `plan` reads registered evidence and reports deferred work. It starts no provider requests and writes no processing artifacts or registry rows. JSON contains `schema_version: 1`, `kind: "historical_pipeline_plan"`, `state`, `source`, `recipe`, `environment`, `inventory`, `stages` and `blockers`.
- `run` creates a retained run, can download data, executes processing children, and records verified outputs. Normalization and Merge register publications. Conversion indexes verified output. `--stop-after normalize.prepare` retains a validated batch before normalization execution. `resume` verifies the original run context and pins before moving to the next eligible step.
- `status` reads the retained report and returns zero when it can read it, even for an interrupted or failed run. Inspect the report's state. `run` and `resume` return 1 for `failed`, 2 for `blocked`, 130 for `interrupted`, and 0 for successful or deliberately stopped runs.
- Global JSON returns the report object.

`run` checks the requested catalogue scopes before archive discovery. It
then resolves historical evidence against the acquired local IDs. On
`resume`, a completed acquisition supplies its original selection. If
preparation was blocked, Forge retries metadata resolution before creating
the batch. Set `FINTHESIS_OFFLINE=1` to prevent provider requests.

In the JSON report, inspect `stages.acquire.catalogue` for the first
catalogue check and `stages.normalize.prerequisites` for the decisions at
preparation. `stages.normalize.specifications` lists the selected evidence
IDs, fingerprints and kinds. A policy inference carries an assumption
about historical applicability. Verification of a Parquet publication
does not independently verify historical contract terms.

For the persisted run, stage, phase and receipt relationships, see [Forge preparation and run evidence](../data-formats/prepared-forge.md).

## Recipe inventory and creation

| Command | Arguments and options | Effect and result |
| --- | --- | --- |
| `ft pipeline list [--sort name] [--order asc\|desc]` | No positional arguments. Name sort and ascending order are the defaults | Reads managed recipes locally. Human output shows stage count, request count, interval, conversion target and structural validity. JSON preserves `schema_version` and the ordered `recipes` name list. An empty library returns zero |
| `ft pipeline new NAME` | Required managed name, with optional `.toml` suffix | Creates a starter recipe and refuses an existing destination. JSON returns `status: "draft_created"` and `path` |

Use a name made of letters, digits, underscores or hyphens, starting with a
letter or digit. Recipe commands accept a managed basename with or without
`.toml`. Directory paths are rejected. `status` and `resume` take exact
retained run IDs. Database flags belong to `plan`, `run` and `resume`.
Human `status` reads the retained report and uses its recorded environment
and registry UUID for an optional index lookup. JSON status returns the
retained report without that extra lookup.

```bash
ft pipeline new example
ft pipeline list --order desc
ft pipeline validate example.toml
ft pipeline plan example --testing
ft pipeline run example --testing
ft pipeline status RUN_ID
ft pipeline resume RUN_ID --testing
```

Local validation success returns zero and confirms the declared structure,
including enabled stages and conversion options. Invalid TOML, unknown recipes,
unreadable reports, and unsupported arguments return 2. A blocked plan also
returns 2 and identifies missing runtime or registry evidence in its summary.
The runtime checks are reported separately from deferred preparation.
Machine plan output adds `runtime_availability` to the existing fields.

A completed run needs no further stage work on resume. When the summary
reports an incomplete run-history index, use exact metadata reconciliation.

```bash
ft runs reconcile --run-id RUN_ID --testing
ft runs reconcile --run-id RUN_ID --testing --apply
```

The selector reviews the latest indexed attempt of that run in the selected
workspace and registry. Apply revalidates retained identity and report
evidence. Successful processing and run-history finalization are separate
results. A run-history warning preserves the processing exit status.
