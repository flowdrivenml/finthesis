<a id="interactive-forge-workspace"></a>

# Forge workspace commands

```bash
ft tui
```

Use the testing registry only when you intend to inspect or change that separate environment.

```bash
ft tui --testing
```

The Textual workspace starts in the selected Forge project. It requires interactive stdin, stdout and stderr, and rejects global `--json`. Production is the default. Use `--production` to select it explicitly or `--testing` to select testing. Operations launched inside the UI use the selected verified registry and can write the same managed data and registry state as their CLI counterparts. See [Forge workspace](../../workflows/forge-tui.md) for screens and interaction. [CLI index](index.md)

## Browser workspace

```bash
ft studio
```

Run one server per checkout and environment. Put `--project-root`, `--config` and other global options before `studio`. The interactive launcher rejects `--json`. See the [Studio guide](../../workflows/studio.md) for private sign-in, notebook sessions and shutdown.

| Invocation | Effect |
| --- | --- |
| `ft studio --no-browser` | Print the private sign-in file and leave browser startup to you. |
| `ft studio --port 8765` | Require this loopback port. Choose a free port between 1 and 65535 or omit the option for automatic selection. |
| `ft studio --testing` | Select testing instead of production. |
| `ft --json studio doctor` | Report the installation and registry checks as JSON. |
| `ft studio doctor --testing --smoke-test` | Check testing and run disposable marimo and Jupyter probes. |
