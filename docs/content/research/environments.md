# Python environments

Choose an interpreter for a project or a single notebook. Two projects can share the same historical data and use different package versions. The testing or production registry stays independent of the Python environment.

## Create an isolated environment

1. Open **Environments** in [Studio](../workflows/studio.md) and choose **New environment**.
2. Enter a name such as `signals`, select Python 3.12, 3.13 or 3.14 and add any extra packages. Use space-separated PyPI names or exact pins such as `seaborn==0.13.2`. Leave this field empty to start with the locked tools.
3. Choose **Create environment**. FinThesis uses uv to install the checkout's Python API, marimo, JupyterLab, language tools, Polars and other research dependencies. Each environment has its own interpreter and installed packages.
4. Under **Assignments**, choose a project and **Project default** or one notebook. Select **Assign environment**. The project default applies to notebooks without an override.

**Standard research** uses the installation's protected interpreter. It is ready after [standard installation](../getting-started/installation.md). Studio cannot install or remove packages there. An isolated environment keeps package changes separate from the application runtime. Use trusted packages. Python environments isolate dependencies, but code still runs with your account's permissions.

![Studio lists Python versions, project and notebook assignments, installed packages and the lock export action](../assets/screens/studio-environments.webp)

*The signals environment has one project default and one notebook override. Expand a package to inspect its declared dependencies.*

## Confirm the active interpreter

Save your work before restarting an editor. Changing an assignment leaves a running session on its original interpreter until you restart it. For JupyterLab a restart affects the project session. In [marimo](marimo.md) or [JupyterLab](notebooks.md), run a cell to inspect the interpreter and the selected FinThesis registry.

```python
import sys
from forge.workflows import Workflows

print(sys.executable)
print(sys.prefix)
ft = Workflows.open()
print(ft.testing, await ft.registry_id())
```

Project defaults and notebook overrides store IDs in `.environments.json` beside `project.toml`. A missing environment blocks launch. Restore it and assign the new ID, or select a different available environment explicitly. Keep the virtual environments under `.install/research-envs/` out of version control.

## Change packages

Open an environment to search installed versions. Expand a package to inspect declared dependencies. **Check for updates** queries the package index for packages you added directly. Update releases an exact pin for the selected package. Remove drops a direct requirement. A package that another dependency needs can remain installed. Upgrade the FinThesis installation to update its locked tools.

Stop sessions using the environment before making changes. FinThesis prepares a separate installation, resolves wheels against the locked toolchain, checks dependencies and installs editor defaults before switching interpreters. A failed operation leaves the previous installation selected. Allow disk space for both revisions during an update.

Use **Offline** when Python and the required packages are available in the uv cache. A missing wheel, an unresolved dependency or an unsupported version stops the operation. Review the error and retry with a compatible pin or with network access.

## Reproduce an environment

Choose **Duplicate** to create a copy with a different name. To share the dependencies, choose **Export lock**. Under **New environment**, choose the JSON file in **Restore from a lock** and enter a new name. The lock records the Python minor version, requested packages and resolved distribution versions. Reproduction requires a compatible platform and the same FinThesis checkout and toolchain. The check rejects a different installed package set.

Keep the FinThesis revision, interpreter patch version, reviewed dataset references and any project parameters with the lock. The lock contains no notebooks, registry or market observations. Assign the recreated environment to the project before opening its notebooks.

## Use the CLI

Run these commands from an installed checkout. `ft env list` shows stable IDs. Commands accept an environment name or ID. `standard` selects the protected installation.

```bash
ft env list
ft env create signals --python 3.13
ft env install signals seaborn==0.13.2
ft env packages signals --search seaborn
ft env show signals
ft research init liquidity --environment signals
ft research notebook liquidity analysis --editor marimo
ft research open liquidity --notebook analysis.py
```

For an existing project use `ft env assign signals liquidity`. For an individual notebook use `ft env assign signals liquidity --notebook analysis.py`. Use `ft research open liquidity --notebook analysis.py --environment standard` for one launch with another interpreter.

```bash
ft env export signals signals.lock.json
ft env sync recreated signals.lock.json
ft env duplicate signals comparison
ft env packages comparison --outdated
ft env update comparison seaborn
ft env remove comparison seaborn
```

Add `--offline` to create, sync, duplicate, install, update or remove to use cached dependencies only. Add `--package NAME` to create to install a package immediately. Repeat it for multiple packages. Export requires a new file and sync requires a new environment name.

Deleting an environment requires an exact name confirmation. Stop active sessions and reassign projects and notebook overrides first. This example removes the unused comparison copy.

```bash
ft env delete comparison --confirm comparison
```

## Use Python

These synchronous management functions share Studio's ownership and package checks. Run them deliberately from a script or a separate notebook session. Keep environment creation and package changes outside reactive cells.

```python
from forge.lab import environments, projects
from forge.shared.paths import ProjectPaths

paths = ProjectPaths.resolve()
project = projects.resolve(paths, "liquidity")
environment = environments.resolve(paths, "signals")
print(environments.details(paths, environment).problem)
print(environments.selected(project, "analysis.py"))
```

Use `environments.inventory(paths)` to list environments, `environments.create(paths, "factors", packages=["seaborn"])` to provision another one and `environments.assign(paths, project, environment)` to set the project default. Continue with [Python workflows](../python/index.md) to prepare historical data.
