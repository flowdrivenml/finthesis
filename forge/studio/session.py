"""Short-lived loopback authorization shared by Studio and foreground editors."""

import asyncio
import hashlib
import os
import secrets
import stat
import sys
import time
import webbrowser
from pathlib import Path

import uvicorn
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response

from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


def private_directory(context: ApplicationContext) -> Path:
    """Per-checkout state, kept apart for Production and Testing."""
    return _private(f"{context.paths.root}:{context.testing}")


def shared_directory(context: ApplicationContext) -> Path:
    """Per-checkout state that is the same in Production and Testing."""
    return _private(str(context.paths.root))


def _private(scope: str) -> Path:
    key = hashlib.sha256(scope.encode()).hexdigest()[:24]
    folder = Path.home() / ".local/state/finthesis/studio" / key
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise FinThesisError("Studio needs a private per-user state directory (mode 0700).")
    return folder


async def wait_for_start(
    server: uvicorn.Server, task: asyncio.Task[None], *, startup_seconds: float = 10
) -> None:
    """Issue a link only after the actual listener is ready to accept it."""
    try:
        async with asyncio.timeout(startup_seconds):
            while not server.started and not task.done():
                await asyncio.wait({task}, timeout=0.025)
    except TimeoutError:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        raise FinThesisError(
            "Local sign-in server startup timed out. Run ft studio doctor."
        ) from None
    if task.done():
        await task
        raise FinThesisError("Local sign-in server could not start. Run ft studio doctor.")


def open_or_print(url: str, *, browser: bool) -> None:
    desktop = sys.platform == "darwin" or any(
        os.getenv(key) for key in ("DISPLAY", "WAYLAND_DISPLAY", "BROWSER")
    )
    if browser and desktop:
        print("Opening your browser…", flush=True)
        try:
            if webbrowser.open(url, new=2):
                print("If no tab appears, repeat the command with --no-browser.", flush=True)
                return
        except (OSError, webbrowser.Error):
            pass
        print("The desktop URL handler is unavailable. Use the link below.")
    print("Open once (valid for 2 minutes): " + url, flush=True)


class Session:
    def __init__(self, port: int, secret: str | None = None):
        self.port = port
        self.address = f"127.0.0.1:{port}"
        self.origin = f"http://{self.address}"
        self.cookie = f"finthesis-{port}"
        # A restarted Studio takes this over, so the open tab stays signed in.
        self._session = secret or secrets.token_urlsafe(32)
        self._tickets: dict[bytes, float] = {}

    def secret(self) -> str:
        """Only for handing to this Studio's own replacement process."""
        return self._session

    def issue(self) -> str:
        """Keep the ticket out of the request URL and referrers."""
        now = time.monotonic()
        self._tickets = {k: v for k, v in self._tickets.items() if v > now}
        if len(self._tickets) >= 16:
            del self._tickets[next(iter(self._tickets))]
        ticket = secrets.token_urlsafe(32)
        self._tickets[b"access=" + ticket.encode()] = now + 120
        return self.origin + "/_start#" + ticket

    def exchange(self, body: bytes) -> bool:
        return self._tickets.pop(body, 0) > time.monotonic()

    def signed_in(self, path: str) -> Response:
        response = Response(status_code=204)
        response.set_cookie(self.cookie, self._session, httponly=True, samesite="strict", path=path)
        return response

    def valid(self, value: str) -> bool:
        return secrets.compare_digest(value.encode(), self._session.encode())

    async def authorize(self, request: Request) -> Response | None:
        """Consume once on this event loop before setting any login cookie."""
        headers = request.headers
        if headers.getlist("host") != [self.address]:
            return Response(status_code=400)
        if request.method == "GET":
            nonce = secrets.token_urlsafe(24)
            return HTMLResponse(
                f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>FinThesis</title><meta name="referrer" content="no-referrer">
<p>Signing in…</p><script nonce="{nonce}">
const ticket = location.hash.slice(1);
history.replaceState(null, "", "/_start");
fetch("/_start", {{ method:"POST", body: new URLSearchParams({{access: ticket}}) }})
.then(response => {{
 if (!response.ok) throw Error();
 location.replace(response.headers.get("Location") || "/");
}}).catch(() => document.querySelector("p").textContent =
 "This sign-in link expired or was already used. Run the launch command again.");
</script></html>""",
                headers={
                    "Cache-Control": "no-store",
                    "Referrer-Policy": "no-referrer",
                    "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
                },
            )
        if (
            request.method != "POST"
            or headers.getlist("origin") != [self.origin]
            or headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded"
            or headers.get("content-length") != "50"  # access= followed by 43 URL-safe characters
            or not self.exchange(await request.body())
        ):
            return Response(status_code=403)
        return None
