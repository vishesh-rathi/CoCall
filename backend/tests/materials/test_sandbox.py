"""Reading untrusted files in a child process: what comes back, and what stops a read."""

import os
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

import anyio
import pytest

from app.materials import confinement, sandbox
from app.materials.sandbox import SandboxLimits
from tests.materials import sandboxed

LIMITS = SandboxLimits(timeout_s=5.0)


async def test_the_result_comes_back_from_another_process() -> None:
    assert await sandbox.run(sandboxed.doubled, 21, returns=int, limits=LIMITS) == 42
    assert await sandbox.run(sandboxed.pid, returns=int, limits=LIMITS) != os.getpid()


async def test_the_reader_sees_none_of_the_servers_environment() -> None:
    # A parser exploited by a crafted file must find no API keys to steal.
    before = dict(os.environ)

    seen = await sandbox.run(sandboxed.environment, returns=dict[str, str], limits=LIMITS)

    # macOS gives every program the last one.
    assert set(seen) <= sandbox.KEPT_ENVIRONMENT | {"__CF_USER_TEXT_ENCODING"}
    assert set(before) - sandbox.KEPT_ENVIRONMENT, "the test needs something to hide"
    assert dict(os.environ) == before


@pytest.mark.skipif(sys.platform != "linux", reason="Only Linux confines the reader")
async def test_a_reader_taken_over_by_a_file_cannot_get_out(tmp_path: Path) -> None:
    assert confinement.gaps() == []
    secret = tmp_path / ".env"
    secret.write_text("KEY=1")

    managed = await sandbox.run(
        sandboxed.escapes, os.getpid(), str(secret), returns=list[str], limits=LIMITS
    )

    assert managed == []
    assert secret.read_text() == "KEY=1"


async def test_a_confined_reader_can_still_load_codecs_and_run_threads() -> None:
    assert await sandbox.run(sandboxed.works_as_parsers_do, returns=str, limits=LIMITS) == "あ"


@pytest.mark.skipif(sys.platform == "linux", reason="A confined reader can't signal")
async def test_a_fork_server_that_died_is_replaced_by_one_without_secrets() -> None:
    with suppress(sandbox.SandboxError):
        await sandbox.run(sandboxed.ends_the_fork_server, returns=int, limits=LIMITS)

    seen = await sandbox.run(sandboxed.environment, returns=dict[str, str], limits=LIMITS)

    assert set(seen) <= sandbox.KEPT_ENVIRONMENT | {"__CF_USER_TEXT_ENCODING"}


async def test_an_answer_of_another_type_is_refused() -> None:
    with pytest.raises(sandbox.SandboxError, match="Not a"):
        await sandbox.run(sandboxed.environment, returns=list[str], limits=LIMITS)


async def test_an_answer_past_its_size_is_refused() -> None:
    small = SandboxLimits(timeout_s=5.0, answer_bytes=10)

    with pytest.raises(sandbox.SandboxError, match="Not an answer"):
        await sandbox.run(sandboxed.environment, returns=dict[str, str], limits=small)


async def test_only_a_few_reads_run_at_once() -> None:
    spans: list[tuple[float, float]] = []

    async def read() -> None:
        spans.append(
            await sandbox.run(sandboxed.span, 0.5, returns=tuple[float, float], limits=LIMITS)
        )

    async with anyio.create_task_group() as group:
        for _ in range(sandbox.MAX_CONCURRENT_READS + 1):
            group.start_soon(read)

    at_once = [sum(start <= at < end for start, end in spans) for at, _ in spans]
    assert max(at_once) == sandbox.MAX_CONCURRENT_READS


async def test_a_passthrough_exception_is_raised_as_it_was() -> None:
    with pytest.raises(sandboxed.Refused, match="not a PDF"):
        await sandbox.run(
            sandboxed.refuses, "not a PDF", returns=int, limits=LIMITS, refusal=sandboxed.Refused
        )


async def test_any_other_exception_is_reported_by_type_without_its_message() -> None:
    with pytest.raises(sandbox.SandboxError) as failed:
        await sandbox.run(sandboxed.breaks, "words from the file", returns=int, limits=LIMITS)

    assert "KeyError" in str(failed.value)
    assert "words from the file" not in str(failed.value)


async def test_running_out_of_memory_is_told_apart() -> None:
    with pytest.raises(sandbox.SandboxMemoryError):
        await sandbox.run(sandboxed.runs_out_of_memory, returns=int, limits=LIMITS)


async def test_a_read_past_its_time_is_killed() -> None:
    started = time.monotonic()

    with pytest.raises(sandbox.SandboxTimeoutError):
        await sandbox.run(sandboxed.sleeps, 30.0, returns=int, limits=SandboxLimits(timeout_s=0.5))

    assert time.monotonic() - started < 5


async def test_a_reader_that_dies_is_an_error_not_a_hang() -> None:
    with pytest.raises(sandbox.SandboxError, match="died"):
        await sandbox.run(sandboxed.dies, returns=int, limits=LIMITS)


@pytest.mark.skipif(sys.platform != "linux", reason="Only Linux enforces RLIMIT_DATA")
async def test_a_read_that_allocates_past_its_memory_is_stopped() -> None:
    small = SandboxLimits(timeout_s=5.0, memory_bytes=256 * 1024**2)

    assert await sandbox.run(sandboxed.allocates, 16, returns=int, limits=small) == 16 * 1024**2
    with pytest.raises(sandbox.SandboxMemoryError):
        await sandbox.run(sandboxed.allocates, 512, returns=int, limits=small)


async def test_serialising_an_upload_does_not_block_the_event_loop() -> None:
    loop_thread = threading.get_ident()

    class Upload:
        def __reduce__(self) -> tuple[type[int], tuple[int]]:
            if threading.get_ident() == loop_thread:
                raise AssertionError("Serialised the upload on the event loop")
            return int, (21,)

    assert await sandbox.run(sandboxed.doubled, Upload(), returns=int, limits=LIMITS) == 42
