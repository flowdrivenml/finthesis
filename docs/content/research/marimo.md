# Research with marimo

FinThesis Studio recommends marimo for new interactive work. Each notebook is a Python source file with explicit cell dependencies. Use [JupyterLab](notebooks.md) to work directly with existing `.ipynb` files. Both editors use the same local projects, selection checks and Python dataset readers.

## Open a project notebook

Follow [the Studio walkthrough](../workflows/studio.md) to review a registered stream and create a notebook with its project, registry, member and time bounds. The notebook keeps references. It needs access to those same files when you reopen the selection.

For a blank notebook in the [liquidity project](getting-started.md#start-a-local-research-project), use a fresh name.

```bash
ft research notebook liquidity analysis --editor marimo
ft research open liquidity --notebook analysis.py
```

Creation takes a stem. Opening takes the existing filename. Use `ft research open liquidity --editor marimo` when there is only one matching notebook. With multiple notebooks, specify the file. The project keeps `analysis.py` in its `notebooks/` directory. Discovery inspects source structure without importing your modules. Ordinary Python scripts belong outside the notebook list.

## Run a bounded analysis

Open the `exploration` notebook created from the synthetic Binance stream in Studio. Review the project, registry and interval, then explicitly run the setup cell. The asynchronous call reopens the reviewed inputs. Wait for it to finish before reading the preview.

1. Run the sampling cell and check the number of members and rows. The sample reads up to eight file members. For each member it takes at most 128 matches from the first 4,096 input rows.
2. Run the controls and table. Choose **trades** under **Event**. The instrument and nanosecond filters apply to this in-memory sample. Changing a filter cannot expand the reviewed interval.
3. Run the summary and chart. For the one-trade window in the walkthrough, only that trade contributes. Select **depth** instead and run the stale filter cell. No depth events qualify in the selected trade stream.
4. To compare two streams, return to Studio and extend the exclusive end to `1793059200000000004` so the interval includes all three events. Apply the change. Open **Use in Research**, expand **Include additional streams** and select the OKX depth stream. Check both identities and their shared bounds before creating the comparison notebook.

![Managed marimo editor with the instrument and event controls, applied nanosecond interval and one synthetic Binance trade](../assets/screens/marimo-preview.webp)

*The table retains the full instrument identifier and the exact event time. The controls filter the sample that the notebook already loaded.*

Running a changed cell marks dependent cells stale under the managed lazy setting. Run a summary when you need the updated value. Its stale prerequisites can run too. Check the [marimo runtime settings](https://docs.marimo.io/guides/configuration/runtime_configuration/) before enabling automatic reactivity. Keep downloads, processing, expensive scans and registry writes outside reactive cells.

## Compare event counts

In the two-stream `exploration` notebook, run the sampling and analysis cells with both instruments and event kinds included. The synthetic window contains one depth update and two trades. Compare the counts with the table before narrowing the filter.

![A marimo event count chart with one depth update and two trades in the synthetic sample](../assets/screens/marimo-events.webp)

*The bars count rows. They tell us how often each event type appears in this sample. A volume comparison would also need quantities and their units.*

## Choose a template

| Template | What to inspect |
| --- | --- |
| `blank` | Start with the question and record observations in your project. |
| `exploration` | Compare sampled trade and depth event counts. |
| `trades` | Count trades by reported side. Volume requires a separate quantity calculation. |
| `depth` | Count level updates by side. Reconstructing the full book requires additional state. |
| `quality` | Compare system timestamp availability. Missing timestamps and gaps in coverage are different conditions. |
| `distribution` | Count events by Unix second on the selected clock. |
| `multi-instrument` | Compare sampled counts by instrument ID across reviewed streams. |
| `parameterized` | Adjust the bucket width from 1 to 60 seconds and recompute the grouped sample. |
| `studies` | Select an inactive [study](studies.md) and an objective. Inspect completed trials on the first page without resuming optimization. |

Start data templates from **Use in Research**. A standalone notebook without reviewed inputs cannot infer which publication you intended. Treat each chart as a view of its stated sample. Inspect partitions and run an explicit [projected query](querying.md) before drawing conclusions about the full dataset.

## Keep the session local

The managed editor listens on loopback with authentication. Opening the editor leaves cells idle. If the browser blocks the new tab, follow the return link for the running notebook in Studio. Save before stopping the session. Reopen through **Notebooks** to edit the same file. Run the setup again to restore its Python state.

The managed defaults enable autosave after 2.5 seconds, Python completion and signature hints. When the checkout is under a temporary location such as `/tmp` on Linux or `/var/folders` on macOS, marimo can require **Save As**. Choose a durable location and verify the saved file before closing. Use Ruff diagnostics and formatting when reviewing changes. Inspect the dependency graph and variables before rerunning a cell. FinThesis keeps managed preferences separate from your personal marimo configuration and disables external AI assistance by default.

## Use both editors

The CLI defaults to JupyterLab when no editor or notebook is specified. To create a separate Jupyter notebook explicitly and open the project, run

```bash
ft research notebook liquidity comparison --editor jupyter
ft research open liquidity --editor jupyter
```

Opening `comparison.ipynb` selects JupyterLab. Choose **FinThesis Research** to use the installed kernel. For a new Studio handoff, select the editor before choosing a template. Changing editors changes the available templates.

For a managed launch without opening a browser, use `ft research open liquidity --notebook analysis.py --no-browser` and open the one-use link on this computer within two minutes. Add `--testing` for a notebook that references testing data. An explicit editor must match the notebook’s extension. Save your changes before stopping the session with Ctrl+C.

## Convert a copy

Use the existing project filenames from the examples above. The first command converts the marimo notebook to Jupyter format. The second converts that copy back to marimo under a fresh name.

```bash
ft research convert liquidity analysis.py copy.ipynb
ft research convert liquidity copy.ipynb converted.py
```

Both filenames are relative to the project’s `notebooks/` directory. Conversion runs in a temporary directory, validates the generated notebook and checks that the original source is unchanged before publishing. It runs no notebook cells, omits saved outputs on export to Jupyter and refuses to overwrite a destination.

Before running the copy, review IPython magics, execution order, duplicate global definitions, widgets and setup. [Moving from Jupyter](https://docs.marimo.io/guides/coming_from/jupyter/) explains the differences in execution order.

If the editor fails, [check the installation and session status](../workflows/studio.md#diagnose-and-repair). Never include authentication links, cookies or private notebook contents in diagnostics.
