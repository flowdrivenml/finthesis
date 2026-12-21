# Python workflows

Build a historical workflow in a notebook or script, then open its outputs through the same dataset reader used by Studio. `Workflows` calls local Forge services directly. You can close Studio and run a script independently.

## Plan your first pipeline

Use the [standard installation](../getting-started/installation.md) and a FinThesis Research notebook. In a checkout notebook, start at the repository root. This plan reads the included [Bybit recipe](../examples/bybit/pipeline.toml) without launching a download.

```python
from forge.workflows import Workflows

ft = Workflows.open()
recipe = ft.load("pipeline", "bybit_quickstart")
plan = await recipe.plan()
print(plan.status, plan.blockers)
```

The recipe requests Bybit BTCUSDT linear perpetual trades and Level 2 events for three UTC days. A plan describes the intended stages. Availability, compatible specifications and physical verification still matter at execution.

## Choose a registry

Managed marimo and JupyterLab sessions inherit their registry and data root. A conflicting selection or a replaced registry stops work. An ordinary script defaults to production. Use `Workflows.open(testing=True)` with the testing database initialized by `./install.sh --dev` or `ft database migrate --testing`. To select a checkout from elsewhere, pass its absolute path as `project_root=Path(...)`.

```python
print(ft.testing, await ft.registry_id())
print(ft.recipes("pipeline"))
```

A numeric archive, publication or file ID has meaning only within its registry. Pass returned results directly between stages to preserve those checks.

## Run deliberately

[Check the catalogue](sources.md) first. Running the following cell can contact providers and write data. Keep it separate from reactive inputs. In marimo, use the [explicit run pattern](execution.md#run-in-a-notebook).

```python
result = await recipe.run()
print(result.status, result.run_id)
publication = await ft.open_dataset(result.require_success())
print(publication.streams())
```

If the operation stopped early, [inspect the retained report](execution.md) before retrying. To keep normalized outputs separate, use [independent stages](processing.md).

## Use a Python script

Save this as `plan.py` in the checkout. Run `.install/runtime/bin/python plan.py` after a standard installation or use `.install/minimal/bin/python` for headless processing. Install the research dependencies for Arrow and Polars.

```python
import asyncio
from forge.workflows import Workflows


async def main():
    ft = Workflows.open()
    recipe = ft.load("pipeline", "bybit_quickstart")
    plan = await recipe.plan()
    print(plan.status, plan.blockers)


if __name__ == "__main__":
    asyncio.run(main())
```

Notebook kernels already have an event loop. Use top-level `await` there. Continue with the [example notebooks](notebooks.md) or look up a method in the [workflow API](api.md).
