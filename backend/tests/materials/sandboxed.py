"""Functions for `materials.sandbox` to run in its child process in tests: importable there."""

import ctypes
import os
import resource
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from app.materials import sandbox

sandbox.preload(__name__)


class Refused(ValueError):
    pass


def doubled(number: int) -> int:
    return number * 2


def refuses(why: str) -> int:
    raise Refused(why)


def breaks(secret: str) -> int:
    raise KeyError(secret)


def runs_out_of_memory() -> int:
    raise MemoryError


def allocates(megabytes: int) -> int:
    return len(bytearray(megabytes * 1024 * 1024))


def sleeps(seconds: float) -> int:
    time.sleep(seconds)
    return 0


def dies() -> int:
    os._exit(3)


def pid() -> int:
    return os.getpid()


def environment() -> dict[str, str]:
    return dict(os.environ)


def _look_into(pid: int) -> None:
    PTRACE_ATTACH = 16
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.ptrace(PTRACE_ATTACH, pid, None, None) < 0:
        raise OSError(ctypes.get_errno(), "ptrace")


def escapes(server: int, secret_file: str) -> list[str]:
    """What code that took over the reader still manages to do, of all it might try."""
    attempts: dict[str, Callable[[], object]] = {
        "read a file": lambda: Path(secret_file).read_text(),
        "write a file": lambda: Path(secret_file).with_name("new").write_text("x"),
        "empty a file": lambda: os.truncate(secret_file, 0),
        "delete a file": lambda: os.unlink(secret_file),
        "change who may read a file": lambda: os.chmod(secret_file, 0o777),
        "list a folder": lambda: os.listdir(Path(secret_file).parent),
        "read the server's environment": lambda: Path(f"/proc/{server}/environ").read_bytes(),
        "open a socket": lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM),
        "open a local socket": lambda: socket.socket(socket.AF_UNIX),
        "signal the server": lambda: os.kill(server, 0),
        "look into the server": lambda: _look_into(server),
        "limit the server": lambda: resource.prlimit(server, resource.RLIMIT_CPU),  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownLambdaType]
        "start a program": lambda: subprocess.run([sys.executable, "-c", ""], check=True),
        "start a process": _fork,
    }
    managed: list[str] = []
    for name, attempt in attempts.items():
        try:
            attempt()
        except OSError:
            continue
        managed.append(name)
    return managed


def _fork() -> None:
    if os.fork() == 0:
        os._exit(0)


def works_as_parsers_do() -> str:
    """Imports a codec no one has yet, and runs a thread."""
    heard: list[str] = []
    thread = threading.Thread(target=lambda: heard.append(b"\x82\xa0".decode("shift_jis_2004")))
    thread.start()
    thread.join()
    return heard[0]


def ends_the_fork_server() -> int:
    os.kill(os.getppid(), signal.SIGKILL)
    return 0


def span(seconds: float) -> tuple[float, float]:
    """When it started and ended, on the clock every process shares."""
    started = time.time()
    time.sleep(seconds)
    return started, time.time()
