# Workflow notebooks

The examples use the installed `forge.workflows` package. Open a downloaded Python file with [marimo](../research/marimo.md) in a configured checkout or save it under a research project's `notebooks/` directory. Keep expensive operations behind an explicit execution control. Check the registry and input references before running a cell.

| Notebook | Question |
| --- | --- |
| [First dataset](../examples/notebooks/workflows/01_first_dataset.py) | How do I review a single instrument? |
| [Multiple instruments](../examples/notebooks/workflows/02_multiple_instruments.py) | Which requests share one interval? |
| [Cross-exchange research](../examples/notebooks/workflows/03_cross_exchange.py) | How do I preserve market and venue identity? |
| [Existing dataset reuse](../examples/notebooks/workflows/04_reuse.py) | What can I query without processing again? |
| [External import](../examples/notebooks/workflows/05_external_import.py) | How do I inspect a recording? |
| [Normalization and merge](../examples/notebooks/workflows/06_normalization_merge.py) | How do I select precise inputs? |
| [Quote conversion](../examples/notebooks/workflows/07_quote_conversion.py) | What are the reference requirements? |
| [Complete pipeline](../examples/notebooks/workflows/08_pipeline.py) | How do I assemble and review a recipe? |
| [Progress and recovery](../examples/notebooks/workflows/09_recovery.py) | Where is the evidence for an interrupted run? |
| [Studio handoff](../examples/notebooks/workflows/10_studio_handoff.py) | How can I reproduce a reviewed recipe? |

Use the same async API with top-level `await` in [JupyterLab](../research/notebooks.md). Studio generates editor-specific files for reviewed workflows. A `.py` marimo notebook and an `.ipynb` document have different cell formats.
