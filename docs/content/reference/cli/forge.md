<a id="interactive-forge-workspace"></a>

# Studio commands

Use [FinThesis Studio](../../workflows/studio.md) to work locally in a browser. The default environment is production. The same numeric ID may refer to a different publication in testing.

## Browser workspace

```bash
ft studio
```

The same command reopens a running server for the selected checkout, registry and settings. Put `--project-root`, `--config` and other global options before `studio`. The interactive launcher rejects `--json`. See the [Studio guide](../../workflows/studio.md) for private sign-in, notebook sessions and shutdown.

| Invocation | Effect |
| --- | --- |
| `ft studio --no-browser` | Print a one-use loopback link valid for two minutes. Keep it private. |
| `ft studio --port 8765` | Require this loopback port. Choose a free port between 1 and 65535 or omit the option for automatic selection. |
| `ft studio --testing` | Select testing instead of production. |
| `ft --json studio doctor` | Report the installation and registry checks as JSON. |
| `ft studio doctor --testing --smoke-test` | Check testing and run disposable marimo and Jupyter probes. |

## Python environment selection

Run `ft env list` to see the available [Python environments](../../research/environments.md). Use a name, its stable UUID or `standard` for the installed FinThesis Research tools. The selected SQLite registry remains independent of the Python environment.

With an existing environment named `analysis`, create a project, add a marimo notebook and open it.

```bash
ft research init liquidity --environment analysis
ft research notebook liquidity trade_flow --editor marimo
ft research open liquidity --notebook trade_flow.py
```

A notebook inherits the project default unless you assign its own environment at creation. JupyterLab remains the default for CLI notebook creation when you omit `--editor`.

```bash
ft research notebook liquidity review --editor jupyter --environment standard
ft research open liquidity --notebook review.ipynb --environment analysis
```

The override on `open` affects only this launch. The next open uses the saved `standard` selection. An unavailable environment stops launch. Save your changes before restarting an editor to switch environments. JupyterLab uses one interpreter for its project session, including notebooks opened from its own file browser. Open a file through Studio or the CLI to apply its saved assignment. Each [marimo](../../research/marimo.md) notebook has its own managed session.
