"""Deterministic labels inferred from explicit repository metadata.

These are inferences from topics, names and descriptions, and are presented as
such. A repository without a recognized signal stays ``unknown``.
"""

from __future__ import annotations

from .definitions import normalize_text
from .models import Repository, ResourceType

_TYPES: tuple[tuple[ResourceType, frozenset[str]], ...] = (
    ("curated-list", frozenset({"awesome", "awesome-list", "curated-list"})),
    ("dataset", frozenset({"dataset", "datasets", "open-data"})),
    ("educational", frozenset({"tutorial", "tutorials", "course", "book", "education"})),
    ("research", frozenset({"research-paper", "paper-implementations", "paper", "paperwithcode"})),
    ("framework", frozenset({"framework"})),
    ("library", frozenset({"library", "python-library", "rust-library", "cpp-library", "sdk"})),
    ("application", frozenset({"application", "desktop-app", "dashboard", "gui", "web-app"})),
)

ECOSYSTEMS: dict[str, frozenset[str]] = {
    "Polars": frozenset({"polars"}),
    "Pandas": frozenset({"pandas"}),
    "NumPy": frozenset({"numpy"}),
    "SciPy": frozenset({"scipy"}),
    "PyTorch": frozenset({"pytorch", "torch"}),
    "JAX": frozenset({"jax"}),
    "TensorFlow": frozenset({"tensorflow"}),
    "Arrow": frozenset({"arrow", "apache-arrow", "pyarrow"}),
    "DuckDB": frozenset({"duckdb"}),
    "CUDA": frozenset({"cuda"}),
}


def resource_type(repository: Repository) -> ResourceType:
    topics = set(repository.topics)
    name = repository.name.casefold()
    if name.startswith("awesome-"):
        return "curated-list"
    for label, signals in _TYPES:
        if topics & signals:
            return label
    if repository.language == "Jupyter Notebook":
        return "notebook"
    text = normalize_text(repository.description or "")
    if " implementation of the paper " in text or " code for the paper " in text:
        return "research"
    for word, label in ((" framework ", "framework"), (" library ", "library")):
        if word in text:
            return label  # type: ignore[return-value]
    return "unknown"


def ecosystems(repository: Repository) -> list[str]:
    signals = set(repository.topics) | {repository.name.casefold()}
    return [label for label, names in ECOSYSTEMS.items() if signals & names]
