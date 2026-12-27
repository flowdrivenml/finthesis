"""Filings of the companies the reader follows, from SEC EDGAR.

SEC asks every program for a contact address. It is typed by the reader, kept in
the local news database and sent to sec.gov only.
"""

import json
import re
from collections.abc import Callable
from typing import Any, cast

from forge.lab.papers.feeds import clean
from forge.shared.errors import FinThesisError

from .models import Found

TICKERS = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{:010d}.json"
FORMS = ("8-K", "10-Q", "10-K")
# Newest first; older filings are not news.
PER_COMPANY = 20
COMPANIES = 40
EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}")

type Get = Callable[[str], bytes]


def agent(contact: str) -> str:
    return f"FinThesis-Studio/1 {contact}"


def _json(body: bytes) -> dict[str, Any]:
    try:
        return cast("dict[str, Any]", json.loads(body))
    except ValueError:
        raise FinThesisError("SEC sent an answer Studio could not read.") from None


def tickers(body: bytes) -> dict[str, tuple[int, str]]:
    """``ticker -> (CIK, company name)``."""
    try:
        return {
            str(row["ticker"]).upper(): (int(row["cik_str"]), clean(str(row["title"]), 120))
            for row in cast("dict[str, dict[str, Any]]", _json(body)).values()
        }
    except (KeyError, TypeError, ValueError, AttributeError):
        raise FinThesisError("SEC sent a company list Studio could not read.") from None


def filings(body: bytes, ticker: str, cik: int, company: str) -> list[Found]:
    try:
        recent = _json(body)["filings"]["recent"]
        rows = zip(
            recent["accessionNumber"],
            recent["form"],
            recent["filingDate"],
            recent["acceptanceDateTime"],
            recent["primaryDocument"],
            strict=True,
        )
        found: list[Found] = []
        for number, form, filed, accepted, document in rows:
            if form not in FORMS:
                continue
            number, document = str(number), str(document)
            if not re.fullmatch(r"[\d-]{10,30}", number) or not re.fullmatch(
                r"[\w.-]{0,200}", document
            ):
                continue
            moment = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z", str(accepted))
            # Without an acceptance time, only the filing day is known.
            published = moment.group(1) + "Z" if moment else str(filed)[:10]
            folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{number.replace('-', '')}/"
            found.append(
                Found(
                    source_id=number,
                    published_at=published,
                    type="Filing",
                    title=f"{company}: Form {form}",
                    url=folder + document,
                    markets=[ticker],
                    source_type=str(form),
                )
            )
            if len(found) == PER_COMPANY:
                break
    except (KeyError, TypeError, ValueError):
        raise FinThesisError("SEC sent filings Studio could not read.") from None
    return found
