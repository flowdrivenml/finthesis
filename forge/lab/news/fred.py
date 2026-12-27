"""Dates of the next US economic releases from FRED, with the reader's own key.

FRED gives a date only, so no hour is ever shown.
"""

import json
from typing import Any, cast

from pydantic import BaseModel

from forge.lab.papers.feeds import clean
from forge.shared.errors import FinThesisError

URL = "https://api.stlouisfed.org/fred/releases/dates"
NOTICE = (
    "This product uses the FRED® API but is not endorsed or certified by the "
    "Federal Reserve Bank of St. Louis."
)
TERMS = "https://fred.stlouisfed.org/docs/api/terms_of_use.html"
# Inflation, jobs, growth and retail sales, by FRED's own release names.
WANTED = {
    "Consumer Price Index",
    "Employment Situation",
    "Gross Domestic Product",
    "Advance Monthly Sales for Retail and Food Services",
}


class NewsRelease(BaseModel):
    date: str
    name: str


def params(key: str, today: str) -> dict[str, str]:
    return {
        "api_key": key,
        "file_type": "json",
        "include_release_dates_with_no_data": "true",
        "realtime_start": today,
        "order_by": "release_date",
        "sort_order": "asc",
        "limit": "1000",
    }


def releases(body: bytes, today: str) -> list[NewsRelease]:
    try:
        rows = cast("list[dict[str, Any]]", json.loads(body)["release_dates"])
        found = {
            (str(row["date"])[:10], clean(str(row["release_name"]), 120))
            for row in rows
            if row["release_name"] in WANTED
        }
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("FRED sent an answer Studio could not read.") from None
    return [NewsRelease(date=day, name=name) for day, name in sorted(found) if day >= today]
