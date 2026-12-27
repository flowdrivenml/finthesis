"""Made-up news for the browser test, stored as a check would leave it."""

from forge.lab.news.models import Found
from forge.lab.news.service import News
from forge.shared.paths import ProjectPaths

store = News(ProjectPaths.resolve().data_root / "news").store
for source, items in {
    "bybit": [
        Found(
            source_id="1",
            published_at="2026-03-10T09:00:00Z",
            type="Listing",
            title="Made-up listing of ABCUSDT",
            url="https://example.test/listing",
            markets=["ABCUSDT"],
        ),
        Found(
            source_id="2",
            published_at="2026-03-09T09:00:00Z",
            type="Delisting",
            title="<b>Made-up</b> delisting of XYZUSDT",
            url="https://example.test/delisting",
            markets=["XYZUSDT"],
        ),
    ],
    "fed": [
        Found(
            source_id="3",
            published_at="2026-03-08",
            type="Speech",
            title="Made-up speech with no hour",
            url="https://example.test/speech",
        )
    ],
}.items():
    store.add(
        source, items, seen_at="2026-03-10T09:00:05Z", watching_since="2026-03-01"
    )
