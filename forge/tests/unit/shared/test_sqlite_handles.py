"""Opening and closing registries on many threads must keep making progress."""

import subprocess
import sys
from pathlib import Path

# SQLite before 3.51.2 deadlocks here within a second without the handle lock.
# A child process, because deadlocked threads cannot be stopped from inside.
_STRESS = """
import sys, threading, time
from pathlib import Path
from forge.shared.database.sqlite import connect, open_database

paths = [Path(sys.argv[1]) / f"{i}.db" for i in range(2)]
for path in paths:
    db = connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE t(x)")
    db.close()

def work(path):
    end = time.monotonic() + 3
    while time.monotonic() < end:
        db = open_database(path)
        db.execute("SELECT count(*) FROM t").fetchone()
        db.close()

threads = [threading.Thread(target=work, args=(paths[n % 2],)) for n in range(24)]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()
"""


def test_concurrent_open_and_close(tmp_path: Path) -> None:
    subprocess.run(
        [sys.executable, "-c", _STRESS, str(tmp_path)],
        cwd=Path(__file__).parents[4],
        check=True,
        timeout=40,
    )
