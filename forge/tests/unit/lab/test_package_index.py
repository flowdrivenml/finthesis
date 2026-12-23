"""PyPI discovery against a mocked index: no network and no package execution."""

import os
from pathlib import Path

import httpx
import pytest

from forge.lab.environments.package_index import INDEX_ACCEPT, PackageCatalog
from forge.shared.errors import FinThesisError

NAMES = ["pandas", "pandera", "pandas-ta", "scikit-learn", "sklearn-pandas", "PyYAML"]


def release(version: str, *, requires: str = ">=3.9", yanked: bool = False) -> list[object]:
    return [
        {
            "filename": f"demo-{version}-py3-none-any.whl",
            "packagetype": "bdist_wheel",
            "requires_python": requires,
            "yanked": yanked,
            "size": 10,
        }
    ]


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/simple/":
        return httpx.Response(
            200,
            headers={"content-type": INDEX_ACCEPT},
            json={"meta": {"api-version": "1.1"}, "projects": [{"name": n} for n in NAMES]},
        )
    return httpx.Response(
        200,
        json={
            "info": {"name": "demo", "version": "2.0", "summary": "Demo"},
            "releases": {
                "1.9": release("1.9"),
                "1.10": release("1.10"),
                "2.0": release("2.0", yanked=True),
                "2.1rc1": release("2.1rc1"),
                "3.0": release("3.0", requires=">=3.14"),
            },
        },
    )


def catalog(path: Path, transport: httpx.MockTransport) -> PackageCatalog:
    return PackageCatalog(path, client_factory=lambda: httpx.Client(transport=transport))


def test_offline_search_without_a_cache_reports_unavailable(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError("offline search reached the network")

    found = catalog(tmp_path, httpx.MockTransport(refuse)).search("pan", offline=True)
    assert found.state == "unavailable"
    assert "pandas" in [item.name for item in found.results]  # curated suggestions


def test_search_ranks_exact_then_prefix_and_survives_a_failed_refresh(tmp_path: Path) -> None:
    index = catalog(tmp_path, httpx.MockTransport(handler))
    assert index.refresh_now()
    names = [item.normalized_name for item in index.search("Pandas", offline=True).results]
    assert names[:2] == ["pandas", "pandas-market-calendars"]
    assert index.search("pyyaml", offline=True).results[0].name == "PyYAML"

    broken = catalog(tmp_path, httpx.MockTransport(lambda request: httpx.Response(503)))
    assert not broken.refresh_now()
    assert "pandera" in [i.name for i in broken.search("pand", offline=True).results]


def test_versions_follow_pep440_and_skip_yanked_prerelease_and_incompatible(
    tmp_path: Path,
) -> None:
    info = catalog(tmp_path, httpx.MockTransport(handler)).metadata("demo", python="3.13")
    assert info.latest_compatible == "1.10"
    assert info.latest_stable == "3.0"
    assert [item.version for item in info.versions] == ["3.0", "2.0", "1.10", "1.9"]
    assert [item.version for item in info.versions if item.selectable] == ["1.10", "1.9"]
    with pytest.raises(FinThesisError):
        catalog(tmp_path, httpx.MockTransport(handler)).metadata("../etc")


def test_well_known_prefix_matches_come_before_alphabetical_ones(tmp_path: Path) -> None:
    catalog = PackageCatalog(tmp_path)
    catalog._set_names({f"numa{i}": f"numa{i}" for i in range(5000)}, {})
    results = catalog.search("num", offline=True, limit=5).results
    assert [r.normalized_name for r in results[:3]] == ["numba", "numpy", "numa0"]
    assert len(results) == 5


@pytest.mark.skipif(
    not os.environ.get("FINTHESIS_TEST_PYPI"), reason="Set FINTHESIS_TEST_PYPI=1 to query PyPI."
)
def test_real_index_search_metadata_and_offline_cache(tmp_path: Path) -> None:
    """Read-only, and nothing is installed."""
    catalog = PackageCatalog(tmp_path)
    assert catalog.refresh_now()
    for name in ("pandas", "numpy", "polars", "scikit-learn", "pyarrow", "matplotlib"):
        exact = catalog.search(name).results[0]
        assert (exact.normalized_name, exact.exact) == (name, True)
        assert name in [r.normalized_name for r in catalog.search(name[:-1]).results]
    project = catalog.metadata("numpy", python="3.13")
    assert project.versions and any(v.compatible for v in project.versions)

    def unreachable() -> httpx.Client:
        def fail(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        return httpx.Client(transport=httpx.MockTransport(fail))

    offline = PackageCatalog(tmp_path, client_factory=unreachable)
    assert offline.search("pandas", offline=True).results[0].exact
    assert offline.metadata("numpy", python="3.13", offline=True).versions
    assert not offline.refresh_now() and offline.search("polars", offline=True).results
