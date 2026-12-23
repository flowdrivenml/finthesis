"""Built-in project templates: a named set of notebooks for one research question.

Notebooks either reuse a built-in notebook template or read a file the user
chooses. None of them ships data or shows a result before it has input.
"""

from dataclasses import dataclass
from string import Template

from forge.lab import editors, projects, scratchpad
from forge.shared.paths import ProjectPaths

_SOURCE = Template('''import marimo

app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import polars as pl

    return mo, pl


@app.cell
def _(mo):
    mo.md("""
    # $title

    $question

    **Data this needs:** a CSV or Parquet file with the columns $columns.
    Nothing is computed until you give one.
    """)
    return


@app.cell
def _(mo):
    path = mo.ui.text(label="CSV or Parquet file", full_width=True)
    path
    return (path,)


@app.cell
def _(mo, path, pl):
    from pathlib import Path

    mo.stop(not path.value.strip(), mo.md("Enter the path of your file above."))
    _file = Path(path.value.strip()).expanduser()
    mo.stop(not _file.is_file(), mo.md("That file does not exist."))
    _read = pl.read_parquet if _file.suffix == ".parquet" else pl.read_csv
    data = _read(_file)
    _missing = sorted({$required} - set(data.columns))
    mo.stop(bool(_missing), mo.md("Missing columns: " + ", ".join(_missing)))
    data = data.drop_nulls([$required])
    mo.stop(data.is_empty(), mo.md("The file has no complete rows."))
    return (data,)


@app.cell
def _($arguments):
$body
    return ($result,)


if __name__ == "__main__":
    app.run()
''')


def _source(title: str, question: str, columns: tuple[str, ...], body: str, result: str) -> str:
    return _SOURCE.substitute(
        title=title,
        question=question,
        columns=", ".join(f"`{c}`" for c in columns),
        required=", ".join(f'"{c}"' for c in columns),
        arguments="data, pl",
        body=body,
        result=result,
    )


_SPREAD = _source(
    "Spread by hour",
    "Which UTC hours have the widest best bid to best ask spread?",
    ("timestamp_ns", "bid", "ask"),
    """    by_hour = (
        data.with_columns(
            pl.from_epoch("timestamp_ns", time_unit="ns").dt.hour().alias("utc_hour"),
            (pl.col("ask") - pl.col("bid")).alias("spread"),
        )
        .group_by("utc_hour")
        .agg(pl.col("spread").median().alias("median_spread"), pl.len().alias("rows"))
        .sort("utc_hour")
    )
    by_hour""",
    "by_hour",
)

_BASIS = _source(
    "Basis",
    "How far is the perpetual price from spot? Both prices must share a quote asset.",
    ("timestamp_ns", "spot", "perpetual"),
    """    basis = data.sort("timestamp_ns").with_columns(
        ((pl.col("perpetual") / pl.col("spot") - 1) * 10_000).alias("basis_bps")
    )
    basis""",
    "basis",
)

_FUNDING = _source(
    "Funding",
    "What did holding a position cost over time? Rates are fractions per interval.",
    ("timestamp_ns", "funding_rate"),
    """    funding = data.sort("timestamp_ns").with_columns(
        pl.col("funding_rate").cum_sum().alias("cumulative_rate")
    )
    funding""",
    "funding",
)

_IMPACT = _source(
    "Impact curve",
    "What would a market buy of a given size cost against one book snapshot? "
    "The file holds the ask levels of that snapshot.",
    ("price", "quantity"),
    """    _asks = data.sort("price").with_columns(pl.col("quantity").cum_sum().alias("filled"))
    impact = _asks.with_columns(
        (
            (pl.col("price") * pl.col("quantity")).cum_sum() / pl.col("filled")
        ).alias("average_price")
    ).with_columns(
        ((pl.col("average_price") / pl.col("price").first() - 1) * 10_000).alias(
            "impact_bps"
        )
    )
    impact""",
    "impact",
)


@dataclass(frozen=True)
class Starter:
    title: str
    description: str
    # File stem, then a built-in notebook template name or complete marimo source.
    notebooks: tuple[tuple[str, str], ...]


STARTERS = {
    "market-microstructure": Starter(
        "Market microstructure",
        "Data quality, book depth, spread by hour and trade flow.",
        (
            ("data_quality", "quality"),
            ("book_depth", "depth"),
            ("spread_by_hour", _SPREAD),
            ("trade_flow", "trades"),
        ),
    ),
    "basis-and-carry": Starter(
        "Basis and carry",
        "Price alignment, basis and funding.",
        (
            ("price_alignment", "cross-exchange"),
            ("basis", _BASIS),
            ("funding", _FUNDING),
        ),
    ),
    "execution-cost": Starter(
        "Execution cost",
        "Trade sizes, book depth and an impact curve.",
        (
            ("trade_sizes", "trades"),
            ("book_depth", "depth"),
            ("impact_curve", _IMPACT),
        ),
    ),
}


def fill(paths: ProjectPaths, project: projects.Project, key: str) -> None:
    """Add a starter's notebooks to a new project. Caller owns the workspace."""
    for name, source in STARTERS[key].notebooks:
        if source.startswith("import marimo"):
            scratchpad.publish(project, name, source)
        else:
            editors.notebook(paths, project.id, name, "marimo", source)
