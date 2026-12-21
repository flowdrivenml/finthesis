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
