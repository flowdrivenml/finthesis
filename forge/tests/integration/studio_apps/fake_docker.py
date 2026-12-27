"""A stand-in for the docker program: no daemon, images or containers.

It remembers what was asked in FAKE_DOCKER_DIR and, for `compose up`, serves the
app's health check. Files there named after a failure make that step fail.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ["FAKE_DOCKER_DIR"])
SERVER = """
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        health = self.path == "/api/health"
        self.send_response(200)
        self.send_header("Content-Type", "application/json" if health else "text/html")
        self.end_headers()
        self.wfile.write(b'{"ok":true,"local":true}' if health else b"<h1>Fake terminal</h1>")
    def log_message(self, *_): pass
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Page).serve_forever()
"""


def flag(name: str) -> bool:
    return (HOME / name).exists()


def values(path: str) -> dict[str, str]:
    lines = Path(path).read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def stop_server() -> None:
    try:
        os.kill(int((HOME / "pid").read_text()), signal.SIGKILL)
    except (OSError, ValueError):
        pass
    (HOME / "pid").unlink(missing_ok=True)


def fail(message: str) -> None:
    print(message, file=sys.stderr)
    sys.exit(1)


def names(kind: str) -> list[str]:
    path = HOME / kind
    return path.read_text().split() if path.exists() else []


def remember(kind: str, items: list[str]) -> None:
    (HOME / kind).write_text("\n".join(items))


def compose(args: list[str]) -> None:
    if args[0] == "version":
        print("2.40.3")
        return
    env: dict[str, str] = {}
    rest: list[str] = []
    while args:
        word = args.pop(0)
        if word in ("--project-name", "--project-directory", "--file"):
            args.pop(0)
        elif word == "--env-file":
            env = values(args.pop(0))
        else:
            rest = [word, *args]
            break
    command, options = rest[0], rest[1:]
    if command == "up" and "postgres" not in options:
        if flag("fail-up") or env["APP_IMAGE"] in names("broken"):
            fail(f"server exited: cannot use {env['APP_DB_PASSWORD']}")
        remember("volumes", ["finthesis-tradoor_pgdata"])
        stop_server()
        if flag("slow"):
            return
        server = subprocess.Popen(
            [sys.executable, "-c", SERVER, env["APP_PORT"]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        (HOME / "pid").write_text(str(server.pid))
        time.sleep(0.3)
    elif command == "stop":
        stop_server()
    elif command == "down":
        stop_server()
        if "--volumes" in options:
            remember("volumes", [])
    elif command == "logs":
        print(f"server  | listening; password {env['APP_LOGIN_PASSWORD']}")
    elif command == "exec":
        program = options[2]
        if program == "pg_dump":
            if flag("fail-backup"):
                fail("pg_dump: error")
            print("-- database")
        elif program == "psql":
            (HOME / "restored").write_text(sys.stdin.read())


def main() -> None:
    args = sys.argv[1:]
    with (HOME / "calls").open("a") as calls:
        calls.write(json.dumps(args) + "\n")
    first = args[0]
    if first == "context":
        print("unix:///var/run/docker.sock")
    elif first == "version":
        if flag("stopped"):
            fail("Cannot connect to the Docker daemon. Is the docker daemon running?")
        if flag("forbidden"):
            fail("permission denied while trying to connect to the Docker daemon socket")
        print("arm64" if flag("arm") else "amd64")
    elif first == "compose":
        compose(args[1:])
    elif first == "info":
        print(HOME)
    elif first == "build":
        if flag("fail-download"):
            fail("fatal: could not resolve host: github.com")
        if flag("full-disk"):
            fail("write /var/lib/docker: no space left on device")
        print("Step 1/9 : FROM rust")
        while flag("building"):
            time.sleep(0.05)
        image = args[args.index("--tag") + 1]
        remember("images", [*names("images"), image])
    elif first == "image":
        if args[1] == "inspect" and args[2] not in names("images"):
            fail("No such image")
        elif args[1] == "ls":
            print("\n".join(names("images")))
        elif args[1] == "rm":
            remember("images", [name for name in names("images") if name != args[2]])
    elif first == "volume":
        if args[2] not in names("volumes"):
            fail("No such volume")
    elif first == "ps":
        if (HOME / "pid").exists():
            print("abc123")


if __name__ == "__main__":
    main()
