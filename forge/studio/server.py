"""One loopback listener per selected checkout and environment."""

import asyncio
import hashlib
import os
import signal
import socket
import stat
import sys
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import Context
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import FrameType
from typing import Any
from urllib.parse import urlsplit

import uvicorn

from forge.shared.database import old_registry
from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipConflictError, acquire_file_lock
from forge.startup.context import ApplicationContext
from forge.studio import lifecycle, recovery
from forge.studio.app import ASSETS, create_app
from forge.studio.session import Session, open_or_print, private_directory, wait_for_start


def identity(context: ApplicationContext) -> bytes:
    parts = (
        context.paths.root,
        context.paths.data_root,
        context.testing,
        context.settings_file,
        context.settings.model_dump_json(),
        sys.prefix,
        os.environ.get("FINTHESIS_DATA_ROOTS"),
        os.environ.get("FINTHESIS_RECORDING_ROOTS"),
        old_registry.identity(context.paths.root, testing=context.testing),
    )
    return hashlib.sha256(repr(parts).encode()).digest()


@asynccontextmanager
async def control(
    folder: Path, session: Session, owner: bytes, closing: Callable[[], bool] = lambda: False
) -> AsyncGenerator[None]:
    """Only the account holding the workspace lock can request another launch."""

    async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(3):
                if await reader.readexactly(len(owner)) == owner:
                    reply = "stopping" if closing() else session.issue()
                    writer.write(reply.encode() + b"\n")
                    await writer.drain()
        except (TimeoutError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    # UNIX addresses are length limited, even for long checkout or home paths.
    address = folder / "control"
    with TemporaryDirectory(prefix="ft-studio-", dir="/tmp") as directory:
        path = Path(directory) / "socket"
        async with await asyncio.start_unix_server(accept, path) as channel:
            if address.is_symlink():
                raise FinThesisError("Invalid Studio control file.")
            # A second launch may arrive before this file becomes visible.
            # Publish the pointer atomically without following stale links.
            with TemporaryDirectory(dir=folder) as pending:
                pointer = Path(pending) / "control"
                pointer.write_text(str(path))
                pointer.replace(address)
            try:
                yield
            finally:
                channel.close()
                address.unlink(missing_ok=True)


def control_socket(folder: Path) -> Path:
    fd = os.open(folder / "control", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        pointer = os.fstat(fd)
        if not stat.S_ISREG(pointer.st_mode) or pointer.st_uid != os.getuid():
            raise ValueError
        path = Path(os.read(fd, 256).decode())
    finally:
        os.close(fd)
    if not path.is_absolute():
        raise ValueError
    info = path.parent.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or not stat.S_ISSOCK(path.lstat().st_mode)
    ):
        raise ValueError
    return path


def unavailable(folder: Path, context: ApplicationContext, *, answered: bool) -> str:
    """Explain why the running instance could not be reopened."""
    flag = " --testing" if context.testing else ""
    if answered:
        record = lifecycle.read_record(folder) or {}
        started = record.get("registry")
        cause = (
            "Registry mismatch: the running Studio uses a different registry."
            if started
            and started != old_registry.identity(context.paths.root, testing=context.testing)
            else "Configuration mismatch: the running Studio was started with different "
            "settings, data roots or installation."
        )
        return f"{cause} Save notebooks, then run ft studio restart{flag}."
    report = lifecycle.status(context.paths.root, context.testing, notebooks=False)
    state = report["state"]
    found = "is not answering" if state == "running" else f"is {state}"
    return f"Studio {found}. " + (report["advice"] or f"Run ft studio restart{flag}.")


async def reconnect(
    folder: Path, owner: bytes, port: int | None, context: ApplicationContext
) -> str:
    answered = False
    url = ""
    try:
        async with asyncio.timeout(4):
            while True:
                try:
                    path = await asyncio.to_thread(control_socket, folder)
                    reader, writer = await asyncio.open_unix_connection(path)
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    # Another invocation can own the lock while its listener starts.
                    await asyncio.sleep(0.05)
            try:
                writer.write(owner)
                await writer.drain()
                url = (await reader.readline()).decode().strip()
                # The listener closes without a ticket when the identity differs.
                answered = not url
            finally:
                writer.close()
            if url == "stopping":
                raise FinThesisError(
                    "Studio is shutting down. Wait a few seconds, then run the command again."
                )
            target = urlsplit(url)
            if (
                target.hostname != "127.0.0.1"
                or not target.port
                or len(target.fragment) != 43
                or url != f"http://127.0.0.1:{target.port}/_start#{target.fragment}"
            ):
                raise ValueError
    except (OSError, ValueError, TimeoutError):
        message = await asyncio.to_thread(unavailable, folder, context, answered=answered)
        raise FinThesisError(message) from None
    assert target.port
    # A ticket proves ownership, not that the listener still serves requests.
    if not await asyncio.to_thread(lifecycle.ready, target.port):
        message = await asyncio.to_thread(unavailable, folder, context, answered=False)
        raise FinThesisError(message)
    if port and target.port != port:
        raise FinThesisError("Studio is already running on another port. Omit --port to reopen it.")
    return url


class Secondary(uvicorn.Server):
    """The foreground Studio handles process signals for both environments."""

    @contextmanager
    def capture_signals(self) -> Generator[None]:
        yield


class Primary(uvicorn.Server):
    """Records that shutdown began before connections finish draining."""

    def __init__(self, config: uvicorn.Config, stopping: Callable[[], None]) -> None:
        super().__init__(config)
        self.stopping = stopping

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self.stopping()
        super().handle_exit(sig, frame)


async def serve(
    context: ApplicationContext,
    *,
    port: int | None,
    browser: bool,
    ready: asyncio.Future[str] | None = None,
    stoppable: bool = False,
    secret: str | None = None,
    restarter: recovery.Restarter | None = None,
    hosted: dict[bool, Session] | None = None,
) -> None:
    """Serve one environment. The first call owns the process and may restart it.

    ``hosted`` collects the sessions of every environment this process serves,
    so that a restart can keep their tabs signed in.
    """
    if not (ASSETS / "index.html").is_file():
        raise FinThesisError("Missing Studio bundle. Run ./install.sh without --minimal.")
    resume = recovery.take_resume(context) if ready is None else {}
    if resume:
        secret = resume["secret"]
    hosted = {} if hosted is None else hosted
    handover: dict[str, Any] = {}
    interrupted = False
    if resume.get("notice"):
        recovery.set_notice(context, resume["notice"])
    folder = private_directory(context)
    owner = identity(context)
    try:
        lock = acquire_file_lock(folder / "owner")
    except OwnershipConflictError:
        url = await reconnect(folder, owner, port, context)
        if ready is not None:
            ready.set_result(url)
        else:
            print("Reopening FinThesis Studio · " + url.split("/_start")[0])
            await asyncio.to_thread(open_or_print, url, browser=browser)
        return
    with lock, socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        # Lets a restart take its port back while old connections are still closing.
        # Linux wants this on the old socket too, and never allows two listeners.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", port or 0))
        except OSError as exc:
            raise FinThesisError("Port unavailable. Choose another --port or omit it.") from exc
        session = Session(listener.getsockname()[1], secret)
        hosted[context.testing] = session
        secondary: asyncio.Task[None] | None = None
        switching = asyncio.Lock()
        signalled = False
        if ready is None:
            # SIGUSR1 releases the second environment without ending this one.
            def release() -> None:
                if secondary is not None and not secondary.done():
                    secondary.cancel()

            with suppress(NotImplementedError, RuntimeError, ValueError):
                asyncio.get_running_loop().add_signal_handler(signal.SIGUSR1, release)
                signalled = True
        with suppress(OSError):
            lifecycle.write_record(
                folder,
                pid=os.getpid(),
                port=listener.getsockname()[1],
                environment="testing" if context.testing else "production",
                project_root=context.paths.root,
                data_root=context.paths.data_root,
                registry=old_registry.identity(context.paths.root, testing=context.testing),
                primary=True if ready is None else False if stoppable else None,
            )

        def stopping() -> None:
            with suppress(OSError):
                lifecycle.mark_stopping(folder, os.getpid())

        async def switch(port: int | None = None, secret: str | None = None) -> str:
            nonlocal secondary
            other = replace(context, testing=not context.testing)
            async with switching:
                if ready is not None or (secondary and not secondary.done()):
                    return await reconnect(private_directory(other), identity(other), None, other)
                started = asyncio.get_running_loop().create_future()
                secondary = asyncio.create_task(
                    serve(
                        other,
                        port=port,
                        browser=False,
                        ready=started,
                        stoppable=signalled,
                        secret=secret,
                        restarter=restarter,
                        hosted=hosted,
                    ),
                    context=Context(),
                )
                await asyncio.wait([started, secondary], return_when=asyncio.FIRST_COMPLETED)
                if secondary.done():
                    await secondary
                return started.result()

        if restarter is None:

            def restart(automatic: bool) -> None:
                other = hosted.get(not context.testing)
                handover.update(
                    root=str(context.paths.root),
                    testing=context.testing,
                    port=session_port,
                    secret=session.secret(),
                    automatic=automatic,
                    notice=recovery.notice(context),
                    other=other and {"port": other.port, "secret": other.secret()},
                )
                server.should_exit = True

            restarter = recovery.Restarter(restart)

        session_port = session.port
        app = create_app(
            context,
            session,
            browser=browser,
            switch=switch,
            restarter=restarter,
            restarted=bool(resume.get("automatic")),
        )
        config = uvicorn.Config(
            app,
            access_log=False,
            log_level="warning",
            proxy_headers=False,
            ws="none",
            server_header=False,
            timeout_graceful_shutdown=30,
        )

        def signal_stop() -> None:
            nonlocal interrupted
            # Someone asked this process to stop, so it must not come back.
            interrupted = True
            stopping()

        server = Secondary(config) if ready is not None else Primary(config, signal_stop)
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await wait_for_start(server, task)
            async with control(folder, session, owner, lambda: server.should_exit):
                if ready is not None:
                    ready.set_result(session.issue())
                else:
                    print(
                        "FinThesis Studio\n\n"
                        f"Environment     {'Testing' if context.testing else 'Production'}\n"
                        "Registry        SQLite\n"
                        f"Address         {session.origin}\n"
                    )
                    if other := resume.get("other"):
                        try:
                            await switch(other["port"], other["secret"])
                        except FinThesisError as exc:
                            print(f"The other environment did not come back: {exc}", flush=True)
                    await asyncio.to_thread(open_or_print, session.issue(), browser=browser)
                    print(
                        "Save notebooks first. Press Ctrl+C to stop Studio and owned sessions.\n"
                        "Run the same command again to reopen Studio.",
                        flush=True,
                    )
                await asyncio.shield(task)
        finally:
            stopping()
            server.should_exit = True
            if secondary is not None and not secondary.done():
                secondary.cancel()
                with suppress(asyncio.CancelledError):
                    await secondary
            if not task.done():
                await task
            hosted.pop(context.testing, None)
            with suppress(OSError):
                lifecycle.remove_record(folder, os.getpid())
    if handover and not interrupted:
        # The lock and the port are free now.
        print("Restarting Studio…", flush=True)
        recovery.relaunch(recovery.relaunch_command(context, handover["port"]), handover)
