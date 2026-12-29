# Getting started with Python

Start with a project and read some of your data. Add a dataset first with [Get data or My data](../workflows/data.md).

The standard installation includes FinThesis Research. In [Studio](../workflows/studio.md), create a project under **Projects**, choose a [Python environment](environments.md), and start a notebook from a [template](templates.md).

## Start a local research project

You can also create a local project and a blank Jupyter notebook from the CLI. This step works offline without a JupyterLab server.

```bash
ft research init liquidity
ft research notebook liquidity exploration
ft research list
ft --json research show liquidity
```

The project descriptor lives at `research/liquidity/project.toml`. CLI creation defaults to `notebooks/exploration.ipynb` inside the project. To create and open a [marimo](marimo.md) notebook instead, use the standard installation and a fresh name.

```bash
ft research notebook liquidity analysis --editor marimo
ft research open liquidity --notebook analysis.py
```

Set `--project-root`
before `research` to select another checkout. A data root override leaves
project discovery unchanged. Use ASCII letters, digits, underscores and
hyphens for names, starting with a letter or digit. UUIDs are reserved.
Supply notebook names without the extension. Existing directories and
notebooks are preserved on conflicts.

Discovery checks direct children of `research/` with a version 1 descriptor. The `templates` directory is reserved.
It leaves unmanaged directories alone and reports unreadable, invalid
or unsupported entries alongside valid projects. Use the listed UUID in
place of a project name if several projects share that name. Moving a
directory within the research root preserves its identity. If a copy
has the same UUID, move the extra directory outside the discovery root
before continuing. For an independent project, initialize a new one and
copy only the research materials into it.

To open the Jupyter notebook, run `ft research open liquidity --notebook exploration.ipynb`. See [opening a project](notebooks.md#open-a-project) for how to start a managed Lab session. For a previous installation, check the [research migration guide](migration.md) before creating another project with the same name.

## Read a dataset

```python
from forge.datastore import data

trades = data("mine/btc/trades", start="2026-01-01", end="2026-02-01")
```

Use the name shown in My data. Continue with [Jupyter examples](notebooks.md) or [marimo](marimo.md).

## Open a checkout notebook

To open notebooks outside a research project, start a separate Lab from the checkout root.

```bash
.install/runtime/bin/python -m jupyterlab
```

Choose the **FinThesis Research** kernel from this installation. A development installation uses `.install/dev/bin/python`. This checkout-wide server runs independently from Studio. Save and stop it in its own terminal.

For a separate manual environment with uv, choose the Python 3 kernel from the Lab you launch here.

```bash
uv sync --project forge --locked --no-default-groups --group lab
uv run --project forge --locked --no-default-groups --group lab jupyter lab
```

This creates or updates `forge/.venv` by default. Keep the environment separate from the managed installation.

## Find a saved result

If you [saved a snapshot](studies.md)
and lost its run UUID, list the local results for your project.

```bash
ft research snapshots liquidity
ft --json research snapshots liquidity --limit 10
```

Copy a run UUID from the listing and replace `RUN_UUID` below to check
the manifest and all saved artifact bytes.

```bash
ft research snapshots liquidity RUN_UUID
```

The listing checks metadata only. Follow the displayed offset for another
page. A scan limit warning means some runs may be missing from the list.
You can still inspect a known UUID directly. A damaged snapshot fails
verification. Changes to outside files appear separately. Both commands
work offline without JupyterLab and leave results unregistered.
