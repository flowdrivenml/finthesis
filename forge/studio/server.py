"""One loopback listener per selected checkout and environment."""

import asyncio
import socket
import webbrowser

import uvicorn

from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipConflictError, acquire_file_lock
from forge.startup.context import ApplicationContext
from forge.studio.app import ASSETS, create_app
from forge.studio.session import Session, private_directory


async def serve(context: ApplicationContext, *, port: int | None, browser: bool) -> None:
    if not (ASSETS / "index.html").is_file():
        raise FinThesisError("Missing Studio bundle. Run ./install.sh without --minimal.")
    folder = private_directory(context)
    try:
        lock = acquire_file_lock(folder / "owner")
    except OwnershipConflictError:
        raise FinThesisError(
            f"Studio already owns this checkout and registry. Open {folder / 'open.html'} "
            "or stop the running instance before changing ports or settings."
        ) from None
    with lock, socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", port or 0))
        except OSError as exc:
            raise FinThesisError("Port unavailable. Choose another --port or omit it.") from exc
        session = Session(folder, listener.getsockname()[1])
        app = create_app(context, session, browser=browser)
        # Access logs must never retain notebook launch data or private selections.
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                access_log=False,
                log_level="warning",
                proxy_headers=False,
                ws="none",
                server_header=False,
                timeout_graceful_shutdown=30,
            )
        )
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            while not server.started and not task.done():
                await asyncio.wait({task}, timeout=0.035)
            if task.done():
                await task
                raise FinThesisError("Studio could not start.")
            session.issue()
            print(
                f"FinThesis Studio · {'Testing' if context.testing else 'Production'} · {session.origin}"
            )
            print(f"Open this private file in your browser: {session.entrance}")
            print(
                "Save notebooks first. Ctrl+C stops Studio, its operations and its notebook sessions.",
                flush=True,
            )
            if browser:
                try:
                    if not await asyncio.to_thread(
                        webbrowser.open, session.entrance.as_uri(), new=2
                    ):
                        print(
                            "Browser unavailable. Open the file above on this computer.", flush=True
                        )
                except (webbrowser.Error, OSError):
                    print("Could not open the browser. Open the file above.", flush=True)
            await asyncio.shield(task)
        finally:
            session.entrance.unlink(missing_ok=True)
            server.should_exit = True
            if not task.done():
                await task
