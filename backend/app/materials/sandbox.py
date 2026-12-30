"""Untrusted files are read in a process of their own, which a bad one can only take down with
it (security review F1, F9).

Parsers of PDF, Word, PowerPoint and Excel files are big C-backed libraries fed whatever anyone
uploads. A crafted file can make one spin for minutes, build gigabytes of tree, or run code of
its own. So `run` calls a reading function in a child process with:
- **a wall-clock timeout**, after which the child is killed;
- **a memory limit** (`RLIMIT_DATA`: the heap and private memory the read allocates, not the
  libraries it has loaded; enforced on Linux, where CoCall runs, while macOS refuses it, so
  there only the timeout holds), past which allocations fail in the child alone;
- **a CPU-time limit** a little past the timeout, in case the parent can't kill it;
- **no secrets**: the fork server starts with only `KEPT_ENVIRONMENT`, so no API key was ever in
  the child's memory;
- **no way out** (`confinement`, on Linux): no network, no files but the code it runs, no other
  process to start, signal or look into;
- **an answer taken as data** (`answers`), never a pickle, which could run code here;
- **at most `MAX_CONCURRENT_READS` at once**, so a burst of uploads can't take all the memory.

What a file that takes over the reader can still do is lie about its own contents.

Children fork from a fork server that has already imported the reading code (each module that
calls `preload` when imported), so each read starts in milliseconds without inheriting the
server's threads, event loop or memory.
"""

import asyncio
import ctypes
import logging
import math
import multiprocessing
import os
import resource
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from multiprocessing import forkserver
from multiprocessing.connection import Connection
from multiprocessing.context import BaseContext
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import cast

import anyio
import anyio.to_thread

from app.materials import answers, confinement

log = logging.getLogger(__name__)

_KILL_WAIT_S = 2.0
_MAX_REASON = 100

MAX_CONCURRENT_READS = 3
KEPT_ENVIRONMENT = frozenset({"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TZ"})


@dataclass(frozen=True, slots=True)
class SandboxLimits:
    timeout_s: float = 120.0
    """Wall-clock time a read may take."""
    memory_bytes: int = 2 * 1024**3
    """Memory a read may allocate, beyond the code it has loaded."""
    answer_bytes: int = 512 * 1024**2
    """What a read may send back."""


class SandboxError(RuntimeError):
    """The read didn't finish: it ran out of time or memory, crashed, or raised."""


class SandboxTimeoutError(SandboxError):
    pass


class SandboxMemoryError(SandboxError):
    pass


_preloaded: list[str] = []


def preload(module: str) -> None:
    """Have the fork server import `module` once, rather than every child: call it as the module
    defining a function to `run` is imported. Only modules named before the first `run` count
    (the fork server starts then); later ones are imported by each child, slower but the same."""
    if module not in _preloaded:
        _preloaded.append(module)


@cache
def _context() -> BaseContext:
    gaps = confinement.gaps()
    if gaps:
        log.warning("Uploads are read without limits on: %s (see confinement)", ", ".join(gaps))
    context = multiprocessing.get_context("forkserver")
    context.set_forkserver_preload(list(_preloaded))
    return context


@contextmanager
def _programs_get_only_the_kept_environment() -> Generator[None]:
    """A program started within has `KEPT_ENVIRONMENT` alone. The fork server takes no environment
    of its own, and `os.environ` is every thread's: only what `exec` hands on is swapped."""
    kept = [f"{name}={os.environ[name]}".encode() for name in KEPT_ENVIRONMENT & set(os.environ)]
    block = (ctypes.c_char_p * (len(kept) + 1))(*kept, None)
    environ = ctypes.c_void_p.in_dll(ctypes.CDLL(None), "environ")
    whole = environ.value
    environ.value = ctypes.addressof(block)
    try:
        yield
    finally:
        environ.value = whole


async def run[T](
    function: Callable[..., T],
    *args: object,
    returns: type[T],
    limits: SandboxLimits,
    refusal: type[Exception] | None = None,
) -> T:
    """`function(*args)` in a child process, checked to be a `returns`: plain data, or dataclasses
    of it. A `refusal` raised there is raised here with the same message; anything else that
    stops the read raises a SandboxError. `function` and its arguments must pickle, and `function`
    be importable at module level.
    """
    async with _readers():
        kind, answer = await _answer(function, args, limits, refusal)
    match kind:
        case "result":
            try:
                return answers.checked(returns, answer)
            except answers.BadAnswerError as error:
                raise SandboxError(str(error)) from None
        case "refused" if refusal is not None:
            raise refusal(str(answer))
        case "memory":
            raise SandboxMemoryError("The read ran out of memory")
        case _:
            raise SandboxError(f"The read failed: {str(answer)[:_MAX_REASON]!r}")


@cache
def _readers() -> anyio.CapacityLimiter:
    return anyio.CapacityLimiter(MAX_CONCURRENT_READS)


async def _answer(
    function: Callable[..., object],
    args: tuple[object, ...],
    limits: SandboxLimits,
    refusal: type[Exception] | None,
) -> tuple[str, object]:
    context = _context()
    with _programs_get_only_the_kept_environment():
        forkserver.ensure_running()  # Restarts one that died, so before every read.
    receiving, sending = context.Pipe(duplex=False)
    child = cast(
        BaseProcess,
        context.Process(  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
            target=_child, args=(sending, function, args, limits, refusal), daemon=True
        ),
    )
    try:
        # The fork server is sent the entire upload, serialised in the calling thread.
        await anyio.to_thread.run_sync(child.start)
        sending.close()
        async with asyncio.timeout(limits.timeout_s):
            # Left behind on a timeout, the thread ends as the child is killed.
            return await anyio.to_thread.run_sync(
                answers.receive, receiving, limits.answer_bytes, abandon_on_cancel=True
            )
    except TimeoutError:
        raise SandboxTimeoutError(f"The read took over {limits.timeout_s:.0f}s") from None
    except EOFError:
        raise SandboxError("The reader died") from None
    except answers.BadAnswerError as error:
        raise SandboxError(str(error)) from None
    finally:
        sending.close()
        if child.pid is not None:
            child.kill()  # Even one that says it has ended: a hostile child can say so and stay.
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(child.join, _KILL_WAIT_S)


def _child(
    sending: Connection,
    function: Callable[..., object],
    args: tuple[object, ...],
    limits: SandboxLimits,
    refusal: type[Exception] | None,
) -> None:
    try:
        _limit(limits)
        confinement.confine()
        answers.send(sending, "result", function(*args))
    except MemoryError:
        answers.send(sending, "memory", "")
    except Exception as error:
        if refusal is not None and isinstance(error, refusal):
            answers.send(sending, "refused", str(error))
        else:
            # The message may quote the file; the type is enough to tell what went wrong.
            answers.send(sending, "failed", type(error).__name__)
    finally:
        sending.close()


def _limit(limits: SandboxLimits) -> None:
    memory = _memory_held() + limits.memory_bytes
    cpu_s = math.ceil(limits.timeout_s) + 5
    for name, value in ((resource.RLIMIT_DATA, memory), (resource.RLIMIT_CPU, cpu_s)):
        try:
            _, hard = resource.getrlimit(name)
            ceiling = value if hard == resource.RLIM_INFINITY else min(value, hard)
            resource.setrlimit(name, (ceiling, ceiling))
        except (ValueError, OSError):
            pass  # Refused here (RLIMIT_DATA on macOS): the timeout still holds.


def _memory_held() -> int:
    """What `RLIMIT_DATA` counts already, before the read: the libraries' own memory."""
    if sys.platform != "linux":
        return 0
    status = Path("/proc/self/status").read_text()
    return next(int(line.split()[1]) for line in status.splitlines() if "VmData" in line) * 1024
