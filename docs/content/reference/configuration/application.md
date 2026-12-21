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

Open **Configuration → Application**. For the default managed application file you can review HTTP limits, terminal mode and color one field at a time. Review the current and proposed values, then apply. Restart Studio to pick up saved application changes. Custom files, storage paths and editor commands require the local editor or terminal workspace.

## Edit from the TUI

Open **Configs → General** to edit and review the selected application file. The schema version is read-only. See the [Configuration Explorer](explorer.md) for validation, field help, and safe application.

## Inspect effective values

The terminal view shows each effective setting and its source. JSON retains the existing settings fields and adds `setting_sources`, keyed by dotted field name. A null source means a built-in default.

```bash
ft config show
ft --json config show
```

Provider-specific rate limits can further constrain HTTP work. Registry files follow [workspace and environment selection](../../getting-started/installation.md#select-a-sqlite-registry). Engine resources use [historical runtime settings](../runtime.md). [Settings model](https://github.com/flowdrivenml/finthesis/blob/main/forge/shared/config/models.py) · [Path resolver](https://github.com/flowdrivenml/finthesis/blob/main/forge/shared/paths.py)
