# Workflow API reference

Import public names from `forge.workflows`. Use `Workflows.open(project_root=None, testing=None, registry_id=None)` to create a handle. A handle holds workspace configuration and pins the registry UUID on first use. Calls acquire their own resources. No Studio server or notebook kernel is needed.

## Construct a recipe

| Method | Result |
| --- | --- |
| `ft.load(family, name)` | A managed recipe with a stale-source check |
| `ft.parse(family, text, name="python")` | An in-memory description from TOML |
| `ft.recipe(model)` | A recipe from a validated domain model |
| `ft.pipeline().acquire(...)` | Acquisition inputs with `include`, `acquisition` and `normalize` |
| `inputs.normalize().merge()` | A pipeline that ends at Merge. Append `.convert(...)` for valuation |
| `ft.acquisition(...)` | A standalone acquisition recipe |
| `await ft.normalization(raw)` | Read-only exact archive binding. Requires applicable evidence. Use `await ft.normalize(raw)` for automatic resolution and processing. |
| `await ft.merging(normalized, file_ids=ids)` | A merge recipe for selected normalized files |
| `await ft.conversion(merged, target=quote, max_staleness_ns=age)` | A conversion bound to one merged publication |

The family names are `acquisition`, `import`, `registration`, `normalize`, `merge`, `convert` and `pipeline`. Read `recipe.model` to inspect the domain model. Use `recipe.to_toml()` or `recipe.export(path)` to retain the configuration.

## Execute and inspect

All calls in this table use `await`. Use `progress=callback` on execution to observe `Progress` events with `action`, `run_id`, `state`, `stage` and `snapshot`. Fields depend on the operation.

| Call | Boundary |
| --- | --- |
| `recipe.validate()` | Validate a selected configuration |
| `recipe.inspect()` | Sample import or registration sources |
| `recipe.plan()` | Plan the request or preview preparation. Registration may retain frozen evidence |
| `recipe.map()` | Query remote acquisition sources |
| `recipe.prepare()` | Prepare standalone normalization, merge or conversion inputs |
| `ft.execute(family, prepared)` | Execute a prepared result or retained job path |
| `recipe.run()` | Execute the recipe through its application service |
| `ft.download(...)`, `ft.normalize(raw)`, `ft.merge(normalized)`, `ft.convert(merged, ...)` | Construct and run an independent operation |
| `ft.runs.list()`, `ft.runs.show(run_id)`, `ft.runs.logs(run_id)`, `ft.runs.report(run_id)` | Inspect history without restarting work |
| `ft.resume(run_id)`, `ft.register(family, evidence)` | Resume a pipeline or recover standalone registration |

The keyword `monitor` defaults to `None`. Pass `monitor="terminal"` to open a [separate native monitor](execution.md#open-a-native-monitor) for processing. Supported calls include `recipe.run()` for normalization, merge, conversion and complete pipelines, plus `ft.normalize()`, `ft.merge()`, `ft.convert()`, `ft.execute()` and `ft.resume()`. Omit the keyword for source acquisition, planning, preparation and `stop_after="normalize.prepare"`. A progress callback can still receive events while the monitor is open.

`Result` exposes `status`, `run_id`, `archive_ids`, `publication_ids`, `file_ids`, `output_refs`, `prepared_path`, `warnings`, `blockers` and the operation-specific `report`. Inspect `result.stage("merge")` for a retained stage result. `require_success()` returns the accepted result or raises `WorkflowError`. This exception can carry `action` and `run_id`. A stopped pipeline may have prepared work without a research output.

## Discovery and research

- `ft.capabilities()` and `ft.recipes(family)` are synchronous. Await `ft.exchanges()`, `ft.markets(exchange=...)`, `ft.instruments(exchange=..., market=...)` and `ft.readiness()`. Explicit `ft.sync` requests missing or stale provider metadata.
- Await `ft.profiles.list()`, `sample(path)`, `inspect(profile)`, `draft(profile_id)`, `validate(source)` or `register(profile_id, source, expected_sha256=...)` on the profiles namespace. A registered profile uses a reviewed fingerprint.
- Await `ft.catalogue.preview(declaration)` before `ft.catalogue.add(declaration)` for an `Exchange`, `Instrument` or `Specification`.
- Await `ft.datasets.find(...)` for registered inventory and `ft.datasets.inspect(...)` for evidence, physical verification and bounded reads. `await ft.open_dataset(result)` selects one unambiguous output. Use `await ft.datasets.open(publication_id=...)`, `file_id` or `output_ref` for exact selection. Continue with the [dataset API](../research/python-api.md).
