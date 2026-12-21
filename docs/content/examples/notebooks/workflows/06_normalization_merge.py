import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo

    from forge.workflows import Workflows

    ft = Workflows.open()
    return ft, mo


@app.cell
def _(ft, mo):
    mo.md(
        f"""
        **FinThesis Research · 06 / 10 · {"Testing" if ft.testing else "Production"}**

        # Normalize exact archives and merge

        Use verified local archive IDs from a completed download, such as notebook 01. Each archive needs a compatible normalization profile and applicable historical instrument specifications. You can stop after normalization and query each publication separately.
        """
    )


@app.cell
def _(mo):
    archives = mo.ui.text(
        label="Local archive IDs, separated by commas", full_width=True
    )
    mo.vstack([archives])
    return (archives,)


@app.cell
async def _(archives, ft, mo):
    _ids = [_value.strip() for _value in archives.value.split(",")]
    mo.stop(not archives.value.strip())
    mo.stop(
        not all(_v.isdecimal() and 0 < int(_v) < 2**63 for _v in _ids),
        mo.md("Use positive registry IDs."),
    )
    normalization = await ft.normalization([int(_id) for _id in _ids])
    mo.vstack(
        [
            mo.md(
                "## Review pinned inputs\nCheck the archive and profile fingerprints before running the Engine."
            ),
            mo.plain_text(normalization.to_toml()),
        ]
    )
    return (normalization,)


@app.cell
def _(mo, normalization):
    run = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label=f"Normalize and register {len(normalization.model.archive_pins)} archives",
        kind="warn",
    )
    consumed = [0]
    mo.vstack([run])
    return consumed, run


@app.cell
async def _(consumed, mo, normalization, run):
    # Consume each click before the first await, including failed attempts.
    mo.stop(run.value <= consumed[0])
    consumed[0] = run.value
    normalized = await normalization.run()
    mo.md(
        f"**{normalized.status}** · Normalized publication IDs {normalized.publication_ids}"
    )
    return (normalized,)


@app.cell
async def _(ft, mo, normalized):
    normalized.require_success()
    merging = await ft.merging(normalized)
    mo.vstack(
        [
            mo.md(
                "## Merge selected files\nCheck the bound primary file IDs and half-open nanosecond interval. The default ordering respects causal depth dependencies. The normalized publications stay registered after the merge."
            ),
            mo.plain_text(merging.to_toml()),
        ]
    )
    return (merging,)


@app.cell
def _(merging, mo):
    merge_now = mo.ui.button(
        value=0,
        on_click=lambda count: count + 1,
        label=f"Merge {len(merging.model.dataset_ids)} files into a timeline",
        kind="warn",
    )
    merged_clicks = [0]
    mo.vstack([merge_now])
    return merge_now, merged_clicks


@app.cell
async def _(ft, merge_now, merged_clicks, merging, mo):
    mo.stop(merge_now.value <= merged_clicks[0])
    merged_clicks[0] = merge_now.value
    merged = await merging.run()
    timeline = await ft.open_dataset(merged)
    timeline.streams()
    return merged, timeline


if __name__ == "__main__":
    app.run()
