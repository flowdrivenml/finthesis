"""A citation from the fields that are known, and no others."""

from .models import Paper

_ESCAPE = {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"} | {
    c: "\\" + c for c in "{}&%$#_"
}


def _safe(value: str) -> str:
    return "".join(_ESCAPE.get(c, c) for c in value)


def text(paper: Paper) -> str:
    parts: list[str] = []
    if paper.authors:
        between = "; " if any("," in name for name in paper.authors) else ", "
        parts.append(between.join(paper.authors))
    if paper.published:
        parts.append(f"({paper.published.year})")
    lead = " ".join(parts)
    sentences = [lead.rstrip(".")] if lead else []
    sentences.append(paper.title.rstrip("."))
    if paper.journal:
        sentences.append(paper.journal.rstrip("."))
    elif paper.arxiv_id:
        sentences.append(f"arXiv:{paper.arxiv_id}")
    elif paper.nber:
        sentences.append(f"NBER Working Paper {paper.nber}")
    where = f"https://doi.org/{paper.doi}" if paper.doi else paper.links[0].url
    return ". ".join(sentences) + ". " + where


def bibtex(paper: Paper) -> str:
    surname = paper.authors[0].split(",")[0].split()[-1] if paper.authors else "paper"
    year = str(paper.published.year) if paper.published else ""
    key = "".join(c for c in surname.lower() if c.isascii() and c.isalnum()) or "paper"
    fields = [
        ("title", _safe(paper.title)),
        ("author", " and ".join(_safe(name) for name in paper.authors)),
        ("year", year),
        ("journal", _safe(paper.journal)),
        ("doi", _safe(paper.doi)),
        ("eprint", paper.arxiv_id),
        ("archivePrefix", "arXiv" if paper.arxiv_id else ""),
        ("number", paper.nber),
        ("institution", "National Bureau of Economic Research" if paper.nber else ""),
        # Braces would end the field; a link never needs them.
        ("url", paper.links[0].url.replace("{", "%7B").replace("}", "%7D")),
    ]
    kind = "article" if paper.journal else "techreport" if paper.nber else "misc"
    body = ",\n".join(f"  {name} = {{{value}}}" for name, value in fields if value)
    return f"@{kind}{{{key}{year},\n{body}\n}}"
