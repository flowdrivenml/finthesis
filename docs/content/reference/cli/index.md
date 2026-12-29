# Forge command index

`ft` and `finthesis` use the same parser. Run `ft` or `ft --help` to browse the
command groups. Follow a family into its nested commands, then use `-h` or
`--help` at the action you want.

| Root help group | Command families |
| --- | --- |
| Getting Started | [Studio](forge.md#browser-workspace) · `ft doctor` |
| Data | `ft data` and `ft instruments`, see [your data](../../workflows/data.md) |
| Research | [marimo](../../research/marimo.md) · [JupyterLab](../../research/notebooks.md) · [Templates](../../research/templates.md) · [Environments](../../research/environments.md#use-the-cli) · [Studies and results](../../research/studies.md) · `ft run` |
| Operations & System | [Engine](engine.md) · `ft config show` |

## Global options

| Option | Behavior |
| --- | --- |
| `-h`, `--help` | Show help for the parser at that position and exit. Running `ft` by itself prints root help. |
| `--version` | Print the installed FinThesis package version and exit. |
| `--project-root PATH` | Select a checkout containing `forge/pyproject.toml` and `engine/`. Resolution checks `FINTHESIS_PROJECT_ROOT`, then the nearest enclosing checkout, then the checkout owning a managed launcher. |
| `--config PATH` | Select an application TOML file relative to the caller's working directory. The workspace default is `data/.config/forge/finthesis.toml`. A missing workspace default uses built-in settings. An explicit missing file is an error. |
| `--json` | Print the command result as JSON on stdout where supported. |

Put root flags before the command.

```bash
ft --project-root . --json config show
ft --json data list
```

## Testing

Actions that offer `--testing` and `--production` use production unless you say otherwise.

## Commands that were removed

The commands for acquisition, datasets, storage, normalization, merge, conversion, pipelines, markets, the catalogue, the database and runs were removed. Each one now prints what to use instead.
