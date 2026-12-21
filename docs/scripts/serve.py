"""Serve the export under the exact GitHub project prefix for browser tests."""

from contextlib import suppress
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class Pages(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        # Browsers cancel speculative route downloads when navigating away.
        with suppress(BrokenPipeError, ConnectionResetError):
            super().do_GET()

    def send_head(self):
        if not self.path.startswith("/finthesis/"):
            self.send_error(404)
            return
        self.path = self.path.removeprefix("/finthesis")
        return super().send_head()

    def log_message(self, format: str, *args: object) -> None:
        if len(args) > 1 and str(args[1]) not in {"200", "304"}:
            super().log_message(format, *args)


if __name__ == "__main__":
    from functools import partial

    ThreadingHTTPServer(("127.0.0.1", 4173), partial(Pages, directory="out")).serve_forever()
