"""What a process reading an untrusted file may no longer do, enforced by the Linux kernel.

`confine` is for code that has been taken over, not just code that misbehaves. Afterwards, and for
good, the process:
- **opens no file** but the interpreter's, the libraries' and CoCall's own code, and those only to
  read (Landlock, Linux 5.13+): not `.env`, nor another process's environment in `/proc`;
- **makes no system call in `_REFUSED`** (seccomp): no sockets, no new processes or programs, no
  signal to, or look into, another process.

Neither needs root or a container feature. Elsewhere (macOS, in development) it does nothing.
`gaps` says what is missing here, for the log.
"""

import ctypes
import errno
import os
import platform
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import app

_PR_SET_SECCOMP = 22
_PR_SET_NO_NEW_PRIVS = 38
_SECCOMP_MODE_FILTER = 2

# Landlock's system calls have the same numbers on every architecture.
_LANDLOCK_CREATE_RULESET = 444
_LANDLOCK_ADD_RULE = 445
_LANDLOCK_RESTRICT_SELF = 446
_LANDLOCK_VERSION_FLAG = 1
_LANDLOCK_RULE_PATH = 1
_READ_FILE = 1 << 2
_READ_DIR = 1 << 3
_FILE_RIGHTS = {1: (1 << 13) - 1, 2: (1 << 14) - 1, 3: (1 << 15) - 1}
"""Every right each Landlock version can withhold; later ones add none that matters here."""

_READABLE = (
    sys.prefix,
    sys.base_prefix,
    str(Path(app.__file__).parent),
    "/usr",
    "/lib",
    "/lib64",
    "/etc/ld.so.cache",
    "/etc/localtime",
    "/etc/mime.types",
    "/dev/null",
    "/dev/urandom",
)
"""Parsers import codecs and open templates as a file calls for them."""


@dataclass(frozen=True, slots=True)
class _Architecture:
    column: int
    """Its place in each row of `_REFUSED`."""
    audit: int
    clone: int


_ARCHITECTURES = {
    "x86_64": _Architecture(column=0, audit=0xC000003E, clone=56),
    "aarch64": _Architecture(column=1, audit=0xC00000B7, clone=220),
}
_REFUSED: dict[str, tuple[int | None, int | None]] = {
    "socket": (41, 198),
    "socketpair": (53, 199),
    "execve": (59, 221),
    "execveat": (322, 281),
    "fork": (57, None),
    "vfork": (58, None),
    "kill": (62, 129),
    "tkill": (200, 130),
    "tgkill": (234, 131),
    "rt_sigqueueinfo": (129, 138),
    "rt_tgsigqueueinfo": (297, 240),
    "ptrace": (101, 117),
    "process_vm_readv": (310, 270),
    "process_vm_writev": (311, 271),
    "prlimit64": (302, 261),
    "truncate": (76, 45),
    "chmod": (90, None),
    "fchmod": (91, 52),
    "fchmodat": (268, 53),
    "chown": (92, None),
    "lchown": (94, None),
    "fchown": (93, 55),
    "fchownat": (260, 54),
    "unshare": (272, 97),
    "setns": (308, 268),
    "bpf": (321, 280),
    "perf_event_open": (298, 241),
    "userfaultfd": (323, 282),
    "add_key": (248, 217),
    "request_key": (249, 218),
    "keyctl": (250, 219),
    "pidfd_send_signal": (424, 424),
    "io_uring_setup": (425, 425),
    "pidfd_open": (434, 434),
    "pidfd_getfd": (438, 438),
    "fchmodat2": (452, 452),
}
"""Each system call refused, by its number on x86_64 and aarch64; None where it has no such call."""
_CLONE3 = 435
_CLONE_THREAD = 0x00010000
_X32_CALLS = 0x40000000
"""x86-64 has a second set of numbers for the same calls, from here up."""


def gaps() -> list[str]:
    """What `confine` can't enforce on this machine; empty when it enforces everything."""
    if sys.platform != "linux":
        return ["system calls", "files"]
    missing: list[str] = []
    if platform.machine() not in _ARCHITECTURES:
        missing.append("system calls")
    if _landlock_version() == 0:
        missing.append("files")
    return missing


def confine() -> None:
    """Give up, for good, everything the module names, except what `gaps` lists. Raises OSError
    if the kernel refuses a limit it supports."""
    if sys.platform != "linux":
        return
    missing = gaps()
    # Both need it: no program run later could win back what is given up here.
    _prctl(_PR_SET_NO_NEW_PRIVS, 1, None)
    if "files" not in missing:
        _allow_only_reading(_READABLE)
    if "system calls" not in missing:
        _refuse(_ARCHITECTURES[platform.machine()])


_libc = ctypes.CDLL(None, use_errno=True)


def _checked(result: int, what: str) -> int:
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, f"{what}: {os.strerror(code)}")
    return result


def _syscall(number: int, *args: int | ctypes.Array[ctypes.c_char] | None) -> int:
    whole = (ctypes.c_long(arg) if isinstance(arg, int) else arg for arg in args)
    return _libc.syscall(ctypes.c_long(number), *whole)


def _prctl(option: int, value: int, pointer: ctypes.Array[ctypes.c_char] | None) -> None:
    unused = ctypes.c_ulong(0)
    result = _libc.prctl(option, ctypes.c_ulong(value), pointer, unused, unused)
    _checked(result, f"prctl {option}")


def _landlock_version() -> int:
    """0 where the kernel has no Landlock, or was started without it."""
    return max(0, _syscall(_LANDLOCK_CREATE_RULESET, None, 0, _LANDLOCK_VERSION_FLAG))


def _allow_only_reading(paths: tuple[str, ...]) -> None:
    assert sys.platform == "linux"
    rights = _FILE_RIGHTS[min(_landlock_version(), max(_FILE_RIGHTS))]
    handled = ctypes.create_string_buffer(struct.pack("=Q", rights), 8)
    ruleset = _checked(_syscall(_LANDLOCK_CREATE_RULESET, handled, 8, 0), "landlock ruleset")
    try:
        for path in filter(os.path.exists, paths):
            opened = os.open(path, os.O_PATH | os.O_CLOEXEC)
            try:
                allowed = _READ_FILE | (_READ_DIR if os.path.isdir(path) else 0)
                rule = ctypes.create_string_buffer(struct.pack("=Qi", allowed, opened), 12)
                added = _syscall(_LANDLOCK_ADD_RULE, ruleset, _LANDLOCK_RULE_PATH, rule, 0)
                _checked(added, "landlock rule")
            finally:
                os.close(opened)
        _checked(_syscall(_LANDLOCK_RESTRICT_SELF, ruleset, 0), "landlock restrict")
    finally:
        os.close(ruleset)


# Classic BPF, as `man 2 seccomp` lays it out: (operation, skip if true, skip if false, operand).
_LOAD = 0x20
_IF_EQUAL = 0x15
_IF_AT_LEAST = 0x35
_IF_ANY_BIT = 0x45
_RETURN = 0x06
_CALL_NUMBER, _CALL_ARCH, _FIRST_ARGUMENT = 0, 4, 16
_KILL = 0x80000000
_ALLOW = 0x7FFF0000
_FAIL_WITH = 0x00050000


def _refuse(on: _Architecture) -> None:
    refused = [n for row in _REFUSED.values() if (n := row[on.column]) is not None]
    denied = (_RETURN, 0, 0, _FAIL_WITH | errno.EPERM)
    allowed = (_RETURN, 0, 0, _ALLOW)
    program = [
        (_LOAD, 0, 0, _CALL_ARCH),
        (_IF_EQUAL, 1, 0, on.audit),
        (_RETURN, 0, 0, _KILL),
        (_LOAD, 0, 0, _CALL_NUMBER),
        (_IF_AT_LEAST, 0, 1, _X32_CALLS),
        denied,
        # clone3's flags are out of a filter's sight; told it doesn't exist, libc uses clone.
        (_IF_EQUAL, 0, 1, _CLONE3),
        (_RETURN, 0, 0, _FAIL_WITH | errno.ENOSYS),
    ]
    for number in refused:
        program += [(_IF_EQUAL, 0, 1, number), denied]
    program += [
        # A library may start a thread, never a process: it would outlive the read.
        (_IF_EQUAL, 0, 3, on.clone),
        (_LOAD, 0, 0, _FIRST_ARGUMENT),
        (_IF_ANY_BIT, 1, 0, _CLONE_THREAD),
        denied,
        allowed,
    ]
    code = b"".join(struct.pack("=HBBI", *instruction) for instruction in program)
    instructions = ctypes.create_string_buffer(code, len(code))
    header = struct.pack("@HP", len(program), ctypes.addressof(instructions))
    _prctl(_PR_SET_SECCOMP, _SECCOMP_MODE_FILTER, ctypes.create_string_buffer(header, len(header)))
