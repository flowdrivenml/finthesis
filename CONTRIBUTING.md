# Contributing to FinThesis

Start with the [developer overview](https://flowdrivenml.github.io/finthesis/development/) and [local setup](https://flowdrivenml.github.io/finthesis/development/setup/). Forge handles configuration, orchestration, workflow validation and dataset access. The Rust Engine processes historical market data. See [Studio architecture](https://flowdrivenml.github.io/finthesis/development/studio/) for the browser client, local API and managed research editors.

## Open an issue

Choose a [bug report, documentation problem or feature request](https://github.com/flowdrivenml/finthesis/issues/new/choose). For a new data source, describe the venue, instrument, sample format and redistribution limits. Use [Discussions](https://github.com/flowdrivenml/finthesis/discussions) for questions and early research ideas.

Remove credentials, personal paths and private data from logs and screenshots. Follow the [security policy](SECURITY.md) for suspected vulnerabilities.

## Submit a pull request

Keep the change focused and explain how to reproduce the behavior. Include relevant tests and documentation. Follow the [testing guide](https://flowdrivenml.github.io/finthesis/development/testing/) for the area you changed. For Studio, follow the [client and browser checks](studio/README.md) with a disposable project. For the handbook, run the [static export and browser checks](docs/README.md) and attach desktop and mobile screenshots for visual changes. Report the checks you ran and any limitations.

## Engineering standards

Reproduce the smallest relevant case, then check affected consumers. Keep application behavior in shared Forge services. When a workflow contract changes, verify equivalent inputs, outputs and error handling through Studio, Python and the CLI. Keep provider tests opt-in. Use disposable registries and research projects. Keep private notebooks, environments, datasets and credentials out of commits.

For historical processing, keep physical checks and file-level evidence in the Rust Engine. Forge selects registered inputs, validates the response against the submitted work and records relationships in SQLite. Reuse the Engine result on fresh success. For recovery, test an interrupted registration and a changed file with the real Engine. See [who reads the bytes](https://flowdrivenml.github.io/finthesis/development/architecture/#who-reads-the-bytes) for the boundary and regression checks.

Prepare a development checkout with `./install.sh --dev --no-launch`. Use `ft studio --testing` for browser checks and review the [research migration guide](https://flowdrivenml.github.io/finthesis/research/migration/) before upgrading an existing checkout. The development installer initializes testing. CLI operations still default to production.

Run Ruff, strict Pyright and pytest for affected Python modules. Use Rustfmt, Clippy and Cargo tests for affected Engine targets. The [testing guide](https://flowdrivenml.github.io/finthesis/development/testing/) lists prerequisites and focused commands. For broader checks, run the following from the repository root.

```bash
uv run --project forge --locked --group dev --group studio pytest -c forge/pyproject.toml forge/tests
cargo test --locked --workspace --all-features
```
