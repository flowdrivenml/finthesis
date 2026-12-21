# Contributing to FinThesis

Start with the [developer overview](https://flowdrivenml.github.io/finthesis/development/) and [local setup](https://flowdrivenml.github.io/finthesis/development/setup/). Forge handles configuration, orchestration, the terminal workspace and dataset access. The Rust Engine processes historical market data. See [Studio architecture](https://flowdrivenml.github.io/finthesis/development/studio/) for the browser client, local API and managed research editors.

## Open an issue

Choose a [bug report, documentation problem or feature request](https://github.com/flowdrivenml/finthesis/issues/new/choose). For a new data source, describe the venue, instrument, sample format and redistribution limits. Use [Discussions](https://github.com/flowdrivenml/finthesis/discussions) for questions and early research ideas.

Remove credentials, personal paths and private data from logs and screenshots. Follow the [security policy](SECURITY.md) for suspected vulnerabilities.

## Submit a pull request

Keep the change focused and explain how to reproduce the behavior. Include relevant tests and documentation. Follow the [testing guide](https://flowdrivenml.github.io/finthesis/development/testing/) for the area you changed. For Studio, follow the [client and browser checks](studio/README.md) with a disposable project. For the handbook, run the [static export and browser checks](docs/README.md) and attach desktop and mobile screenshots for visual changes. Report the checks you ran and any limitations.
