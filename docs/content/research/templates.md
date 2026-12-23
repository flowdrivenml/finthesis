# Notebook templates

Save a recurring analysis once, then start each investigation with a fresh notebook. Open **Templates** in [Studio](../workflows/studio.md) to search by name, topic or tag. Filter by editor and collection. Select a template to preview the source, dependencies and parameters.

![Studio template gallery showing the dataset inspection template and its dependencies, source preview and creation action](../assets/screens/studio-templates.webp)

*The gallery shows built-in templates even before you create a project. Select a project to include its private collection.*

## Start a notebook

Choose **Use template**, review the project and [Python environment](environments.md), and name the new notebook. Studio recommends [marimo](marimo.md#choose-a-template) for reactive research. Choose [JupyterLab](notebooks.md) for a native `.ipynb` notebook. Each copy remains editable independently of the template.

For an analysis that requires market data, start in **Datasets**. Choose a publication or indexed output, stream and time interval, then select **Use in Research**. Choose the project, editor and template. Review the exact inputs before creating the notebook. The generated setup reopens those references when you run it. If the registry is empty, begin with a blank notebook or [prepare data](../workflows/index.md).

| Collection | Availability | Location or reference |
| --- | --- | --- |
| Built-in | Read-only. Choose **Duplicate** to customize a copy. | `builtin:exploration` |
| Personal | Shared across projects in this installation. | `research/templates/notebooks/` |
| Project | Only available in the selected project. | `research/liquidity/templates/` for the liquidity project |

Personal references keep the `workspace:` qualifier. A name can exist in several collections or editors. Use the qualified reference from the details panel to identify the intended template.

## Write a new template

1. Select the [project](getting-started.md#start-a-local-research-project) where you want to edit. Choose **New template**. Enter a name such as `trade-frequency`, select the editor and scope, and optionally set a description, tags and preferred environment.
2. Choose **Create and open draft**. Write your analysis in the notebook editor. Save the file before returning to Studio. The draft stays in the project's `notebooks/` directory and appears separately in **Templates** until publication.
3. Choose **Review template**. Check imports, inputs and the independent source copy. To make a value adjustable, select an eligible assignment such as `window = 30` and review again. Its current value becomes the default. Only unambiguous single-line scalar assignments qualify.
4. Choose **Publish template**. If the source changed after review, repeat the review. Publication saves an independent copy and its descriptor. It leaves the draft notebook on disk.

Use **Edit** to prepare a new draft of a personal or project template. **Rename** changes the reference for future use. **Delete** requires confirmation and removes the template from the gallery. Previous source versions stay in the local `.template-history/` directory beside the template collection. Existing notebooks remain unchanged.

## Save an existing analysis

Open **Notebooks**, select the file, choose **Edit**, then **Save as Template**. For a notebook from another location, choose **Import notebook** in **Templates**. Both routes review the source without executing cells. Native marimo files require an app with notebook cells. Jupyter imports clear execution counts, outputs and transient metadata.

If the original contains a generated dataset binding, explicitly select **Replace the generated dataset binding**. Check the preview and choose new inputs through **Use in Research** when creating the next notebook. Keep custom logic separate from the generated setup cell. Review paths, identifiers and bindings in your own analysis code manually.

Review every cell before sharing or running a copy. Static checks can flag common credentials and absolute paths but cannot establish that arbitrary code is safe. Import hints can omit dynamic dependencies. Install trusted dependencies explicitly in the intended environment.

**Export** downloads the reusable notebook source. To use it elsewhere, import it into the destination gallery. Recreate descriptor settings such as tags, environment preferences and parameters there. The source contains no bundled datasets or Python environment.

## Use the CLI or Python

Import a saved marimo notebook from the current directory and preview a new copy in the liquidity project.

```bash
ft template create signals --from ./analysis.py
ft template list --editor marimo
ft template show workspace:signals --editor marimo
ft template validate workspace:signals --editor marimo
ft research notebook liquidity study --editor marimo --template workspace:signals --preview
```

Check the proposed file and repeat the final command with `--confirm DIGEST` in place of `--preview`, using the returned digest. Pass `--project liquidity` to `ft template create` for a project-specific import. For Jupyter use `--editor jupyter` or omit the lookup flag. See [versioned Jupyter templates](notebooks.md#reuse-a-notebook-template) for parameter declarations.

From an installed Python environment, inspect the same inventory without starting Studio.

```python
from forge.lab import projects
from forge.lab.projects import templates
from forge.shared.paths import ProjectPaths

paths = ProjectPaths.resolve()
project = projects.resolve(paths, "liquidity")
for item in templates.inventory(paths, project, editor="marimo"):
    print(item.reference, item.fingerprint)
```
