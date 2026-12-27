"""Code links, research notebooks and follows. No network."""

import ast
import json
from datetime import date
from pathlib import Path

import pytest

from forge.lab import editors, projects
from forge.lab.papers import links, notebook
from forge.lab.papers.models import Entry, Paper, PaperLink
from forge.lab.papers.service import Papers
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

HOSTILE = (
    '""")\nimport os\nos.system(\'echo hi\')\n# <img src=x onerror=alert(1)> '
    "[x](javascript:alert(1)) $\\def$ {{7*7}} `run`"
)


EDITORS: tuple[editors.Editor, ...] = ("marimo", "jupyter")


def paper(**values: object) -> Paper:
    base: dict[str, object] = {
        "title": "Order flow",
        "sources": ["arxiv"],
        "links": [PaperLink(source="arxiv", url="https://arxiv.org/abs/2601.00001")],
        "arxiv_id": "2601.00001",
    }
    return Paper.model_validate(base | values)


@pytest.fixture
def paths(tmp_path: Path) -> ProjectPaths:
    found = ProjectPaths(tmp_path, tmp_path / "data")
    projects.initialize(found, "study")
    return found


def test_hostile_text_stays_text_in_both_notebooks(paths: ProjectPaths) -> None:
    hostile = paper(title=HOSTILE, authors=[HOSTILE], abstract=HOSTILE)
    marimo = notebook.create(paths, "study", "one", "marimo", hostile)
    source = marimo.read_bytes()
    assert editors.marimo_source(source)
    tree = ast.parse(source)
    imports = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert set(imports) == {"marimo"}
    calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert calls == {"marimo.App", "mo.md", "app.run"}

    jupyter = notebook.create(paths, "study", "two", "jupyter", hostile)
    cells = json.loads(jupyter.read_text())["cells"]
    assert {c["cell_type"] for c in cells} == {"markdown"}
    text = "\n".join(c["source"] for c in cells)
    for markup in ("<img", "](", "`run`", "{{", "$\\"):
        assert markup not in text
    assert [c["source"] for c in cells[1:]] == [
        f"## {name}" for name in ("Question", "Data", "Method", "Results")
    ]


def test_an_existing_notebook_is_never_replaced(paths: ProjectPaths) -> None:
    for editor in EDITORS:
        made = notebook.create(paths, "study", "one", editor, paper())
        made.write_text("mine")
        with pytest.raises(FinThesisError):
            notebook.create(paths, "study", "one", editor, paper())
        assert made.read_text() == "mine"
    with pytest.raises(FinThesisError):
        notebook.create(paths, "study", "../escape", "marimo", paper())


def test_only_identifiers_link_a_repository() -> None:
    assert links.mentioned("see https://arxiv.org/pdf/2601.00001v2 and doi 10.1000/ABC.") == {
        "arxiv:2601.00001",
        "doi:10.1000/abc",
    }
    assert links.mentioned("Order flow, version 2601.00001 of nothing") == set()
    listing = " ".join(f"arXiv:2601.{n:05}" for n in range(links.MOST + 1))
    assert links.mentioned(listing) == set(), "A reading list is not anyone's code."


def library(tmp_path: Path, hidden: set[str] = set()) -> Papers:  # noqa: B006
    repositories = [
        (1, "a/named", "Code for arXiv:2601.00001"),
        (2, "b/similar", "Order flow"),
    ]
    papers = Papers(
        list,
        tmp_path / "data",
        tmp_path / "cache",
        lambda _: [],
        repositories=lambda: repositories,
        hidden_repositories=lambda: hidden,
    )
    papers.store.replace(
        [
            Entry(
                paper=paper(authors=["Lovelace, Ada"], code_links=["https://github.com/c/linked"]),
                finance="x",
                first_seen=date(2026, 1, 1),
            )
        ]
    )
    return papers


def test_every_link_says_how_it_was_found(tmp_path: Path) -> None:
    papers = library(tmp_path)
    found = {c.name: c for c in papers.detail("arxiv:2601.00001").repositories}
    assert set(found) == {"c/linked", "a/named"}
    assert "abstract" in found["c/linked"].how[0] and found["c/linked"].repository is None
    assert "arXiv id" in found["a/named"].how[0] and found["a/named"].repository == 1
    assert [p.title for p in papers.for_repository(1)] == ["Order flow"]
    assert papers.for_repository(2) == [] and papers.for_repository(9) == []


def test_hidden_repositories_are_not_offered(tmp_path: Path) -> None:
    papers = library(tmp_path, {"c/linked"})
    assert [c.name for c in papers.detail("arxiv:2601.00001").repositories] == ["a/named"]


def test_follows_count_what_arrived_since_the_last_visit(tmp_path: Path) -> None:
    papers = library(tmp_path)
    papers.follow("author", "Ada Lovelace")
    papers.follow("search", "order flow")
    author, search = papers.overview().follows
    assert (author.total, author.new, search.total, search.new) == (1, 0, 1, 0)
    newer = paper(
        title="More order flow",
        authors=["Ada Lovelace"],
        arxiv_id="2601.00002",
        links=[PaperLink(source="arxiv", url="https://arxiv.org/abs/2601.00002")],
    )
    papers.store.replace([*papers.store.entries(), Entry(paper=newer, finance="x")])
    assert [f.new for f in papers.overview().follows] == [1, 1]
    assert len(papers.search("following", follow=author.id).items) == 2
    papers.seen(author.id)
    assert [f.new for f in papers.overview().follows] == [0, 1]
    papers.unfollow(search.id)
    assert [f.value for f in papers.overview().follows] == ["Ada Lovelace"]
