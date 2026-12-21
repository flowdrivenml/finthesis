"""Validate the static Pages artifact and the application-facing documentation contract."""

import csv
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "out"
CONTENT = ROOT / "content"
PREFIX = "/finthesis/"
ORIGIN = "https://flowdrivenml.github.io"


class Page(HTMLParser):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.anchors: Counter[str] = Counter()
        self.links: list[tuple[str, str]] = []
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "link" and attributes.get("rel") == "preconnect":
            return
        if anchor := attributes.get("id"):
            self.anchors[anchor] += 1
        for key in ("href", "src", "poster"):
            if link := attributes.get(key):
                self.links.append((tag, link))
        if srcset := attributes.get("srcset"):
            self.links.extend((tag, value.split()[0]) for value in srcset.split(","))


type Navigation = str | list[Navigation] | dict[str, Navigation]


def routes(items: Navigation) -> list[str]:
    if isinstance(items, str):
        return [items]
    if isinstance(items, dict):
        items = list(items.values())
    return [route for item in items for route in routes(item)]


def main() -> None:
    managed = ROOT.parent / "data/.config/workflows/data_engineering/pipeline/bybit_quickstart.toml"
    download = CONTENT / "examples/bybit/pipeline.toml"
    if managed.read_bytes() != download.read_bytes():
        raise SystemExit("The documentation download must match the managed Bybit recipe.")
    pages = {path: Page(path) for path in SITE.rglob("*.html")}
    if SITE / "index.html" not in pages:
        raise SystemExit("Build the documentation site first.")
    problems: set[str] = set()
    evidence: set[str] = set()
    for source, page in pages.items():
        relative = source.relative_to(SITE)
        for anchor, count in page.anchors.items():
            if count > 1:
                problems.add(f"{relative} -> duplicate #{anchor}")
        for tag, link in page.links:
            url = urlsplit(urljoin(ORIGIN + PREFIX + str(relative), link))
            if url.scheme == "data":
                continue
            if url.netloc != urlsplit(ORIGIN).netloc:
                if url.netloc == "github.com" and (
                    match := re.fullmatch(
                        r"/flowdrivenml/finthesis/(?:blob|tree)/main/(.+)", url.path
                    )
                ):
                    reference = unquote(match[1])
                    evidence.add(reference)
                    if not (ROOT.parent / reference).exists():
                        problems.add(f"{relative} -> missing implementation {reference}")
                if tag != "a":
                    problems.add(f"{relative} -> remote dependency {link}")
                continue
            if not url.path.startswith(PREFIX):
                problems.add(f"{relative} -> outside Pages prefix: {link}")
                continue
            target = (SITE / unquote(url.path.removeprefix(PREFIX))).resolve()
            if target.is_dir():
                target /= "index.html"
            fragment = unquote(url.fragment)
            if (
                not target.is_relative_to(SITE)
                or not target.is_file()
                or (fragment and target in pages and fragment not in pages[target].anchors)
            ):
                problems.add(f"{relative} -> {link}")
    if not (SITE / "search.json").is_file():
        problems.add("Missing static search index")
    navigation = routes(json.loads((ROOT / "navigation.json").read_text()))
    sources: list[str] = []
    anchors = 0
    for path in CONTENT.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        name = path.relative_to(CONTENT)
        if path.suffix not in {".md", ".mdx"}:
            asset = SITE / name
            if not asset.is_file() or path.read_bytes() != asset.read_bytes():
                problems.add(f"Missing or changed asset {name}")
            if path.suffix == ".ipynb" and not json.loads(path.read_text())["cells"]:
                problems.add(f"Empty notebook {name}")
            continue
        route = re.sub(r"(^|/)index$", "", str(name.with_suffix(""))) or "introduction"
        sources.append(route)
        built = SITE / route / "index.html"
        if built not in pages:
            problems.add(f"Missing route {route}")
            continue
        for anchor in re.findall(r'<a id="([^"]+)">', path.read_text()):
            anchors += 1
            if pages[built].anchors[anchor] != 1:
                problems.add(f"{route} -> expected exactly one #{anchor}")
        html = built.read_text()
        if 'class="katex-error"' in html or "<h1 " not in html:
            problems.add(f"Missing title or invalid equation in {route}")
    if sorted(navigation) != sorted(sources) or len(set(sources)) != len(sources):
        problems.add(f"Duplicate route or navigation mismatch {set(navigation) ^ set(sources)}")
    redirects = json.loads((ROOT / "redirects.json").read_text())
    for old, new in redirects.items():
        redirect = SITE / old / "index.html"
        if (
            new not in sources
            or redirect not in pages
            or ("a", PREFIX + new + "/") not in pages[redirect].links
        ):
            problems.add(f"Invalid redirect {old} -> {new}")
    with (ROOT / "inventory.csv").open() as inventory:
        for record in csv.DictReader(inventory):
            if record["route"] not in sources and record["route"] not in redirects:
                problems.add(f"Unaccounted page {record['source']}")
    if problems:
        raise SystemExit("\n".join(sorted(problems)))
    print(
        f"Checked {len(sources)} pages, {anchors} explicit anchors, {len(redirects)} redirects, "
        f"{len(evidence)} repository paths, links, assets, notebooks and the Bybit recipe."
    )


if __name__ == "__main__":
    main()
