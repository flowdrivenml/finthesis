"""The real Studio server with a deterministic GitHub and PyPI. No network."""

import os
from pathlib import Path
from typing import Any

import httpx

from forge.lab.discovery.github import GitHub
from forge.lab.discovery.login import Login
from forge.lab.environments import package_index
from studio.tests import fixture

OFFLINE = Path(os.environ["DISCOVER_OFFLINE"])


def item(
    identity: int, name: str, language: str, stars: int, *topics: str
) -> dict[str, Any]:
    return {
        "id": identity,
        "full_name": "acme-research/" + name,
        "owner": {"id": 77, "login": "acme-research"},
        "description": f"Test repository {name} with a description long enough to be truncated "
        "on a card so the layout is exercised properly by this check.",
        "language": language,
        "topics": list(topics),
        "stargazers_count": stars,
        "forks_count": identity,
        "license": {"spdx_id": "MIT"},
        "created_at": "2022-01-01T00:00:00Z",
        "pushed_at": "2026-01-01T00:00:00Z",
    }


REPOSITORIES = [
    item(1, "lobster", "Rust", 900, "order-book", "high-frequency-trading"),
    item(2, "bookworm", "Python", 700, "order-book", "backtesting"),
    item(3, "replay", "Python", 500, "backtesting"),
    # General technology: found only by the unpaired searches tool readers ask for.
    item(4, "framer", "Rust", 5000, "dataframe"),
]
README = (
    "<h1>Lobster</h1><p>Replay an order book.</p>"
    '<script>window.hacked = 1</script><img src="https://tracker.invalid/p.png" '
    'alt="badge" onerror="window.hacked = 1"><a href="javascript:window.hacked=1">bad link</a>'
    '<iframe src="https://tracker.invalid"></iframe><pre><span class="pl-k">fn</span> main</pre>'
    "<p>pip install lobster</p>"
)


POLLS = [0]


def sign_in(path: str) -> httpx.Response:
    """The device flow: a code, a few waits, then approval."""
    if path == "/login/device/code":
        POLLS[0] = 0
        return httpx.Response(
            200,
            json={
                "device_code": "test-device-code",
                "user_code": "WDJB-MJHT",
                "verification_uri": "https://github.com/login/device",
                "expires_in": 900,
                "interval": 1,
            },
        )
    POLLS[0] += 1
    if POLLS[0] < 4:
        return httpx.Response(200, json={"error": "authorization_pending"})
    return httpx.Response(200, json={"access_token": "test-token"})


def github(request: httpx.Request) -> httpx.Response:
    if OFFLINE.exists():
        raise httpx.ConnectError("offline")
    path = request.url.path
    if request.url.host == "github.com":
        return sign_in(path)
    if path == "/user":
        return httpx.Response(200, json={"login": "test-reader", "id": 77})
    if request.url.host == "avatars.githubusercontent.com":
        return httpx.Response(404)
    if path == "/search/repositories":
        words = request.url.params["q"].split()
        topics = [w.removeprefix("topic:") for w in words if w.startswith("topic:")]
        found = [r for r in REPOSITORIES if topics and set(topics) <= set(r["topics"])]
        return httpx.Response(200, json={"total_count": len(found), "items": found})
    if path.endswith("/readme"):
        return httpx.Response(200, text=README)
    if path.endswith("/releases"):
        return httpx.Response(200, json=[])
    if path.endswith("/starred"):
        return httpx.Response(200, json=REPOSITORIES[2:3])
    return httpx.Response(404)


def pypi(request: httpx.Request) -> httpx.Response:
    if request.url.path != "/pypi/lobster/json":
        return httpx.Response(404)
    wheel = {"filename": "lobster-1.2.0-py3-none-any.whl", "packagetype": "bdist_wheel"}
    info = {
        "name": "lobster",
        "version": "1.2.0",
        "summary": "Order book replay",
        "project_urls": {"Source": "https://github.com/acme-research/lobster"},
    }
    return httpx.Response(
        200,
        json={"info": info, "releases": {"1.2.0": [wheel]}, "urls": [wheel]},
    )


GitHub._new_client = staticmethod(  # type: ignore[method-assign]
    lambda: httpx.Client(transport=httpx.MockTransport(github))
)
Login._new_client = staticmethod(  # type: ignore[method-assign]
    lambda: httpx.Client(transport=httpx.MockTransport(github))
)
# The real password store is never touched.
Login.__init__.__kwdefaults__["vault"] = lambda: None
os.environ["FINTHESIS_GITHUB_CLIENT_ID"] = "Iv1.test"
package_index.catalog._client_factory = lambda: httpx.Client(  # pyright: ignore[reportPrivateUsage]
    transport=httpx.MockTransport(pypi)
)

if __name__ == "__main__":
    fixture.run()
