"""Central package categories and non-installing research discovery suggestions."""

import re
from collections.abc import Iterable


def normalize_name(value: str) -> str:
    """Apply the PEP 503 project-name normalization rule."""
    return re.sub(r"[-_.]+", "-", value).lower()


CATEGORIES: dict[str, set[str]] = {
    "FinThesis infrastructure": {"finthesis"},
    "Data processing": {"polars", "pandas", "pyarrow", "duckdb", "narwhals"},
    "Numerical computing": {"numpy", "scipy", "numba"},
    "Statistics": {"statsmodels", "arch", "pingouin"},
    "Machine learning": {"scikit-learn", "xgboost", "lightgbm", "catboost", "joblib"},
    "Deep learning": {"torch", "tensorflow", "jax", "keras"},
    "Optimization": {"optuna", "cvxpy", "nevergrad", "hyperopt"},
    "Time series": {"statsforecast", "sktime", "darts"},
    "Visualization": {"matplotlib", "plotly", "altair", "seaborn", "rerun-sdk"},
    "Experiment tracking": {"mlflow", "optuna-dashboard"},
    "Financial research": {"quantlib", "pandas-market-calendars", "pandas-datareader"},
    "Notebook infrastructure": {
        "jupyter",
        "jupyterlab",
        "ipykernel",
        "marimo",
        "nbformat",
        "nbconvert",
    },
    "Development tools": {"ruff", "pytest", "black", "pyright", "mypy"},
    "Storage and databases": {"sqlalchemy", "alembic", "redis"},
    "Networking": {"httpx", "requests", "aiohttp", "urllib3"},
}

CURATED_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Data processing", ("polars", "pandas", "pyarrow", "duckdb")),
    ("Numerical computing", ("numpy", "scipy", "numba")),
    ("Statistics", ("statsmodels", "arch", "pingouin")),
    ("Machine learning", ("scikit-learn", "xgboost", "lightgbm", "catboost")),
    ("Deep learning", ("torch", "tensorflow", "jax")),
    ("Optimization", ("optuna", "cvxpy", "nevergrad")),
    ("Time series", ("statsforecast", "sktime", "darts")),
    ("Visualization", ("matplotlib", "plotly", "altair", "seaborn", "rerun-sdk")),
    ("Experiment tracking", ("mlflow", "optuna-dashboard")),
    ("Financial research", ("QuantLib", "pandas-market-calendars")),
)

CURATED_NAMES = frozenset(
    normalize_name(name) for _, packages in CURATED_CATEGORIES for name in packages
)


def category(name: str) -> str:
    normalized = normalize_name(name)
    return next(
        (label for label, names in CATEGORIES.items() if normalized in names),
        "Other",
    )


def curated() -> list[dict[str, object]]:
    """Return the discovery catalogue without implying installation or endorsement."""
    return [{"name": label, "packages": list(packages)} for label, packages in CURATED_CATEGORIES]


def iter_curated() -> Iterable[str]:
    return (name for _, packages in CURATED_CATEGORIES for name in packages)
