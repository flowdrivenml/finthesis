"""Made-up papers for the browser test, stored as a refresh would leave them."""

import time
from datetime import date

from forge.lab.papers.models import Entry, Match, Paper, PaperLink
from forge.lab.papers.service import Papers

MICRO = "market-microstructure-developer"


def entry(number: str, title: str, day: int, strength: int, **values: object) -> Entry:
    base: dict[str, object] = {
        "title": title,
        "authors": ["Test Author", "Second Author"],
        "published": date(2026, 3, day),
        "sources": ["arxiv"],
        "arxiv_id": number,
        "links": [PaperLink(source="arxiv", url=f"https://arxiv.org/abs/{number}")],
        "abstract": "A made-up abstract about queue position.",
        "status": "preprint",
    }
    return Entry(
        paper=Paper.model_validate(base | values),
        matches=[
            Match(topic=MICRO, strength=strength, reason="title says “order book”")
        ],
        finance="listed under q-fin.TR",
    )


store = Papers(list).store
store.replace(
    [
        entry(
            "2603.00001",
            "Synthetic queue position study",
            10,
            3,
            code_links=["https://github.com/example/queue"],
        ),
        entry("2603.00002", "Synthetic spread study", 12, 1),
        entry(
            "",
            "Synthetic <b>working paper</b> without abstract",
            11,
            2,
            arxiv_id="",
            repec="RePEc:x:y:1",
            sources=["nep-rmg"],
            abstract="",
            status="working_paper",
            links=[
                PaperLink(source="nep-rmg", url="https://d.repec.org/n?u=RePEc:x:y:1")
            ],
        ),
        entry(
            "",
            "Synthetic classic article",
            1,
            1,
            arxiv_id="",
            doi="10.1000/classic",
            sources=["classics-x"],
            journal="Journal of Made-up Finance",
            status="published",
            classic=True,
            citations=1234,
            abstract="",
            published=date(1999, 1, 1),
            links=[
                PaperLink(source="classics-x", url="https://doi.org/10.1000/classic")
            ],
        ),
    ]
)
store.note("arxiv", now=time.time(), error="", received=2)
store.note("nep-rmg", now=time.time(), error="", received=1)
