"""Bounded HTTPS requests to the listed hosts, at the pace each source asks."""

import fcntl
import os
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from forge.shared.errors import FinThesisError

from .feeds import MAX_BYTES

# No name, address or other detail of the person using Studio.
AGENT = "FinThesis-Studio/1 (local research feed)"
RETRIES = 2
MAX_WAIT = 30.0

type Fetch = Callable[[str, dict[str, str] | None], bytes]


class ComeBackLater(FinThesisError):
    """The source asked for a pause longer than one request should wait."""

    def __init__(self, seconds: float) -> None:
        super().__init__("The source asked Studio to come back later.")
        self.seconds = seconds


@contextmanager
def paced(
    folder: Path,
    seconds: float,
    sleep: Callable[[float], None] = time.sleep,
    name: str = "arxiv",
) -> Generator[None]:
    """One request at a time, `seconds` apart, across every process of this user."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = os.open(folder / f"{name}.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            last = float(os.read(handle, 64) or b"0")
        except ValueError:
            last = 0.0
        # A clock that jumped back must not stall forever.
        sleep(min(seconds, max(0.0, last + seconds - time.time())))
        try:
            yield
        finally:
            os.lseek(handle, 0, os.SEEK_SET)
            os.ftruncate(handle, 0)
            os.write(handle, str(time.time()).encode())
    finally:
        os.close(handle)


def get(
    client: httpx.Client,
    url: str,
    hosts: list[str],
    params: dict[str, str] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    seen: dict[str, str] | None = None,
    send: dict[str, str] | None = None,
    agent: str = AGENT,
) -> bytes:
    """The body of an HTTPS address on one of `hosts`; every redirect is rechecked."""
    # `send` carries conditional headers; an unchanged answer is then empty.
    attempt = redirects = 0
    while True:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in hosts or parts.port not in (None, 443):
            raise FinThesisError("The source redirected somewhere Studio does not contact.")
        try:
            with client.stream(
                "GET",
                url,
                params=params,
                headers={**(send or {}), "User-Agent": agent},
                follow_redirects=False,
            ) as response:
                status = response.status_code
                if status in (301, 302, 307, 308) and redirects < 3:
                    redirects += 1
                    url, params = urljoin(url, response.headers.get("location", "")), None
                    continue
                if status == 304 and send:
                    return b""
                if status == 200:
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise FinThesisError("The source sent more than Studio will read.")
                    if seen is not None:
                        seen.update(response.headers)
                    return bytes(body)
                wait = response.headers.get("retry-after", "")
        except httpx.HTTPError:
            raise FinThesisError("The source could not be reached.") from None
        if status not in (429, 503) or attempt >= RETRIES:
            raise FinThesisError(f"The source answered with error {status}.")
        attempt += 1
        delay = float(wait) if wait.isdigit() else 5.0 * attempt
        if delay > MAX_WAIT:
            raise ComeBackLater(delay)
        sleep(max(delay, 3.0))
