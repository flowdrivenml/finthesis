"""One invented project with invented data, for the community browser test."""

import os
from pathlib import Path

from my_data_seed import days, market, put

from forge.datastore.store import Store
from forge.getdata import use
from forge.lab import projects
from forge.startup.context import build_context


def main() -> None:
    if not Path.home().name.startswith("finthesis-studio-"):
        raise RuntimeError("Only for a temporary test home.")
    context = build_context(
        project_root=Path(os.environ["FINTHESIS_PROJECT_ROOT"]), testing=True
    )
    projects.initialize(
        context.paths, "test-funding-study", description="Test question about funding?"
    )
    project = projects.resolve(context.paths, "test-funding-study")
    store = Store(context.paths, testing=True)
    held = days("2024-01-01", "2024-01-03")
    for name, kind in (
        ("bybit/linear/btcusdt/funding", "funding"),
        ("bybit/linear/btcusdt/bars-1d", "bars-1d"),
    ):
        put(store, name, kind, held, 100, markets=[market("bybit", "BTC")])
        use.record(store, project, name)


if __name__ == "__main__":
    main()
