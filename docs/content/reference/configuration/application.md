# Application settings

Forge reads an explicit global `--config PATH` relative to the caller's directory, or the workspace's default `data/.config/forge/finthesis.toml`. Upgrades recognize the previous filename in the same directory. If both names are present, resolve the conflict before continuing. If the default is absent, Forge uses built-in settings. A settings file left one directory higher under `data/.config/` can trigger a migration diagnostic if the managed file is absent. An explicit missing path is an error. Select the workspace with `--project-root`, then `FINTHESIS_PROJECT_ROOT`, then discovery from the current directory. Outside a checkout, managed launchers fall back to their installation root. A workspace has `forge/pyproject.toml` and `engine/`. Storage path values are resolved from the workspace. The recipe libraries continue to live under its configuration directory.

## Fields and defaults

All fields below are optional. Unknown keys and unintended type coercions are rejected.

| Path | Type and constraint | Default and meaning |
| --- | --- | --- |
| <a id="setting-version"></a>`version` | Integer, exactly 1 | `1`, application schema |
| <a id="setting-storage.data_root"></a>`storage.data_root` | Nonblank path string | `"data"`, root for managed raw bytes, publications and runs |
| <a id="setting-presentation.mode"></a>`presentation.mode` | `progress` or `silent` | `progress`, terminal progress preference |
| <a id="setting-presentation.color"></a>`presentation.color` | `auto`, `always`, or `never` | `auto`, color policy |
| <a id="setting-presentation.editor"></a>`presentation.editor` | Nonblank string | Omitted, editor resolution uses the environment or available fallback |
| <a id="setting-http.requests_per_second"></a>`http.requests_per_second` | Finite positive number | `2.0` requests per second |
| <a id="setting-http.max_concurrent"></a>`http.max_concurrent` | Integer 1–64 | `4` concurrent requests |
| <a id="setting-http.timeout_seconds"></a>`http.timeout_seconds` | Finite positive number in seconds | `30.0` |
| <a id="setting-http.max_attempts"></a>`http.max_attempts` | Integer 1–10 | `3` attempts |

## Edit from Studio

Open **Configuration → Application**. The default managed file supports edits to HTTP limits, terminal mode and color. [Stage linked edits](explorer.md), review the values and apply them together. Restart Studio to pick up saved application changes. Custom settings files and editor commands require a local editor. The schema version stays read-only.

To offer a limited set of existing storage directories in Studio, start it with `FINTHESIS_DATA_ROOTS` set to their absolute paths separated by colons. Use trusted directories without symlinks. Check the basename and directory identity before reviewing `storage.data_root`. Applying the change does not move files or rewrite paths in retained evidence. Restart Studio and verify `ft config show` before processing new inputs.

## Execution monitoring

The CLI [native execution monitor](../cli/engine.md#native-execution-monitor) requires `presentation.mode = "progress"`. Request it explicitly with `--tui` on a supported command.

[Studio’s monitor preferences](../../workflows/studio.md#watch-execution-in-a-terminal) are saved separately in its private per-user state directory. Each checkout has separate testing and production preferences. They do not change the command line, workflow recipes, Python defaults or Engine runtime TOML.

## Inspect effective values

The terminal view shows each effective setting and its source. JSON retains the existing settings fields and adds `setting_sources`, keyed by dotted field name. A null source means a built-in default.

```bash
ft config show
ft --json config show
```

Provider-specific rate limits can further constrain HTTP work. Registry files follow [workspace and environment selection](../../getting-started/installation.md#select-a-sqlite-registry). Engine resources use [historical runtime settings](../runtime.md). [Settings model](https://github.com/flowdrivenml/finthesis/blob/main/forge/shared/config/models.py) · [Path resolver](https://github.com/flowdrivenml/finthesis/blob/main/forge/shared/paths.py)
