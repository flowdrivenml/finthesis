"""Bounded Linux/macOS PTY exercise for the native Engine monitors."""

import errno
import fcntl
import json
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path


def run(args, expected, *, on_screen=None, release=None, cancel=False):
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))
    before = termios.tcgetattr(slave)
    env = {**os.environ, "TERM": "xterm-256color"}
    env.pop("FINTHESIS_TUI_HOLD", None)
    env.pop("FINTHESIS_MONITOR_DIR", None)
    process = subprocess.Popen(
        args,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        env=env,
    )
    output = bytearray()

    def pump(until):
        deadline = time.monotonic() + 8
        while not until():
            if time.monotonic() >= deadline:
                raise AssertionError(f"PTY timed out: {bytes(output[-4000:])!r}")
            drain(0.05)

    def drain(timeout):
        if select.select([master], [], [], timeout)[0]:
            try:
                output.extend(os.read(master, 65536))
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                return False
            return True
        return False

    try:
        if cancel:
            pump(lambda: b"\x1b[?1049h" in output)
            os.write(master, b"\x03")
        if on_screen is not None:
            pump(lambda: on_screen in output)
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 16, 65, 0, 0))
            details_start = len(output)
            os.write(master, b"d")
            pump(lambda: b"Job details" in output[details_start:])
            os.write(master, b"\x1b[B\x1b[6~")
            help_start = len(output)
            os.write(master, b"?")
            pump(lambda: b"Keyboard help" in output[help_start:])
            os.write(master, b"\x03")
            pump(lambda: b"INTERRUPT" in output)
            assert process.poll() is None, (
                "conversion returned before the blocked worker was released"
            )
            release()
        pump(lambda: process.poll() is not None)
        while drain(0.05):
            pass
        assert process.returncode == expected, bytes(output[-4000:])
        assert b"\x1b[?1049h" in output and b"\x1b[?1049l" in output
        assert b"\x1b[?25h" in output
        assert termios.tcgetattr(slave) == before, "raw mode was left enabled"
        return bytes(output)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)
        os.close(master)
        os.close(slave)


def observer(binary, directory, action):
    """The viewer must exit even if its owner survives the terminal emulator."""
    status = {
        "operation": "pipeline",
        "stage": "normalize",
        "state": "running",
        "owner": os.getpid(),
        "inline": action == "cancel",
        "hold": True,
        "message": "",
    }
    (directory / "status.json").write_text(json.dumps(status))
    master, slave = pty.openpty()
    termios.tcsetwinsize(slave, (34, 111))
    original = termios.tcgetattr(slave)
    child = subprocess.Popen(
        [binary, "--observe", directory],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        env={**os.environ, "TERM": "xterm-256color"},
    )

    def wait_for(predicate):
        deadline = time.monotonic() + 4
        while not predicate():
            assert time.monotonic() < deadline and child.poll() is None, action
            if select.select([master], [], [], 0.02)[0]:
                os.read(master, 65536)

    try:
        wait_for(
            lambda: (
                (directory / "ready").read_text().strip() == str(child.pid)
                if (directory / "ready").exists()
                else False
            )
        )
        termios.tcsetwinsize(slave, (18, 67))
        wait_for(
            lambda: (
                (directory / "size").exists()
                and (directory / "size").read_text() == "67 16"
            )
        )
        if action == "hangup":
            # Kill no processes. Dropping the PTY master alone must suffice.
            os.close(master)
            master = -1
        else:
            if action == "detach":
                os.write(master, b"d")
                wait_for(lambda: (directory / "navigation").exists())
            os.write(master, b"q" if action == "detach" else b"\x03")
        code = child.wait(timeout=3)
        if master != -1:
            assert code == 0 and termios.tcgetattr(slave) == original
        assert (directory / "cancel").exists() == (action == "cancel")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=3)
        if master != -1:
            os.close(master)
        os.close(slave)


mode, *command = sys.argv[1:]
if mode.startswith("detached"):
    with tempfile.TemporaryDirectory() as channel:
        root = Path(channel)
        (root / "size").write_text("111 34")
        result = subprocess.run(
            command,
            check=False,
            env={
                **os.environ,
                "FINTHESIS_MONITOR_DIR": channel,
                "FINTHESIS_TUI_HOLD": "1",
            },
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=15,
        )
        expected = 1 if mode == "detached-failed" else 0
        assert result.returncode == expected, result
        assert b"\x1b" not in result.stdout + result.stderr
        if "--managed-output" in command:
            assert not result.stdout
        frame = json.loads((root / "frame.json").read_bytes())
        assert (frame["width"], frame["height"]) == (111, 34)
        text = "".join(frame["palette"][i]["symbol"] or " " for i in frame["indices"])
        assert "Ctrl+C" not in text and "Backspace" in text, text
        assert mode.split("-", 1)[1].upper() in text, text
        if mode == "detached-complete":
            for action in ("detach", "hangup", "external-control-c", "cancel"):
                observer(command[0], root, action)
    sys.exit(0)

if mode in {"normalization", "merge", "cancel"}:
    result = Path(command[command.index("--result-file") + 1])
    screen = run(
        [*command, "--tui"], 130 if mode == "cancel" else 0, cancel=mode == "cancel"
    )
    after = screen.rsplit(b"\x1b[?1049l", 1)[-1].strip()
    if mode == "cancel":
        assert (
            json.loads(result.read_bytes())["error"]["message"]
            == "normalization cancelled"
        )
    elif mode == "normalization":
        assert b"NORMALIZATION" in screen
        assert json.loads(after.splitlines()[-1]) == json.loads(result.read_bytes())
        assert b"Published manifest:" in after
    else:
        assert b"Merge" in screen and b"Manifest" in after
    sys.exit(0)

assert mode == "conversion"
binary, job_path = map(Path, command)
job = json.loads(job_path.read_text())
output = Path(job["output"]["dataset_path"])
assert output.parent == job_path.parent
args = [str(binary), "--job", str(job_path), "--tui"]
screen = run([*args, "--materialize"], 0)
assert b"MATERIALIZED (UNPUBLISHED)" in screen
assert b"\r\nPUBLISHED" not in screen
assert output.with_suffix(".staging").is_dir() and not output.exists()
screen = run([*args, "--publish"], 0)
assert b"PUBLISHED" in screen and b"Manifest " in screen and b"12 rows" in screen
assert (output / "manifest.json").is_file()

job["output"]["dataset_path"] = str(output.parent / "rejected")
job_path.write_text(json.dumps(job))
inventory = Path(job["input_merge"]) / "publication-checksums.json"
evidence = inventory.read_bytes()
inventory.write_bytes(b"{}")
screen = run(args, 1)
assert b"FAILED" in screen and b"pin mismatch" in screen
assert not Path(job["output"]["dataset_path"]).exists()

inventory.unlink()
os.mkfifo(inventory)
gate = os.open(inventory, os.O_RDWR | os.O_NONBLOCK)


def release_inventory():
    global gate
    os.write(gate, evidence)
    os.close(gate)
    gate = None


try:
    screen = run(
        args,
        130,
        on_screen=b"SOURCE VALIDATION",
        release=release_inventory,
    )
    assert b"Conversion interrupted" in screen
    assert not Path(job["output"]["dataset_path"]).with_suffix(".staging").exists()
finally:
    if gate is not None:
        os.close(gate)
    inventory.unlink()
    inventory.write_bytes(evidence)

# Terminal setup failure must abort before any conversion writes.
failed_setup = subprocess.run(
    [*args, "--run"],
    stdin=subprocess.DEVNULL,
    check=False,
    capture_output=True,
    text=True,
    timeout=5,
)
assert failed_setup.returncode == 1 and "dashboard error" in failed_setup.stderr, (
    f"Expected dashboard error (exit 1), got {failed_setup.returncode}\n"
    f"stdout: {failed_setup.stdout}\nstderr: {failed_setup.stderr}"
)
rejected = Path(job["output"]["dataset_path"])
assert not rejected.exists()
assert not rejected.with_suffix(".staging").exists()
