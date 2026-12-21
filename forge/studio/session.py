"""Local browser entrance via a private, rotating one-use form."""

import hashlib
import os
import secrets
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile

from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


def private_directory(context: ApplicationContext) -> Path:
    # One owner per checkout and registry environment, including alternate settings.
    key = hashlib.sha256(f"{context.paths.root}:{context.testing}".encode()).hexdigest()[:24]
    folder = Path.home() / ".local/state/finthesis/studio" / key
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise FinThesisError("Studio needs a private per-user state directory (mode 0700).")
    return folder


class Session:
    def __init__(self, directory: Path, port: int):
        self.address = f"127.0.0.1:{port}"
        self.origin = f"http://{self.address}"
        self.entrance = directory / "open.html"
        self.cookie = f"finthesis-{port}"
        self._session = secrets.token_urlsafe(32)
        self._challenge = ""

    def issue(self) -> None:
        """Only the locally opened form knows the sign-in value, never a URL."""
        challenge = secrets.token_urlsafe(32)
        with NamedTemporaryFile("w", dir=self.entrance.parent, delete=False) as file:
            file.write(f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>Open FinThesis Studio</title><meta name="referrer" content="no-referrer">
<form method="post" action="{self.origin}/_start">
<input type="hidden" name="access" value="{challenge}">
<button>Open FinThesis Studio</button></form>
<script>document.forms[0].submit()</script></html>""")
        Path(file.name).replace(self.entrance)
        self._challenge = challenge

    def exchange(self, body: bytes) -> str | None:
        if not self._challenge or not secrets.compare_digest(
            body, b"access=" + self._challenge.encode()
        ):
            return None
        self.issue()
        return self._session

    def valid(self, value: str) -> bool:
        return secrets.compare_digest(value.encode(), self._session.encode())
