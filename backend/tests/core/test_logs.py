import logging
import os
import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from pkgutil import iter_modules

import pytest

import app
from app.core.config import REPOSITORY_ROOT, Settings
from app.core.logs import AREAS, configure_logging, reset_logging

ENTRY = re.compile(
    r"^\d{2}-[A-Z][a-z]{2}-\d{4} \d{2}:\d{2}:\d{2} [AP]M \| (?P<level>\w+) +\| (?P<area>\w+) +\| "
    r"(?P<message>.*)$"
)


@pytest.fixture
def log_file(tmp_path: Path) -> Iterator[Path]:
    path = configure_logging(Settings(log_file=tmp_path / "logs" / "backend.log"))
    yield path
    reset_logging()


def entries(log_file: Path) -> list[re.Match[str]]:
    lines = log_file.read_text().splitlines()
    matches = [ENTRY.match(line) for line in lines]
    assert all(matches), lines
    return [m for m in matches if m]


def test_each_part_of_the_backend_logs_to_the_one_file_labelled_with_its_part(
    log_file: Path,
) -> None:
    logging.getLogger("app.meetings.service").info("Agent joined")
    logging.getLogger("app.api.routes.export").warning("Export failed")

    [meetings, api] = entries(log_file)
    assert (meetings["level"], meetings["area"], meetings["message"]) == (
        "INFO",
        "meetings",
        "Agent joined",
    )
    assert (api["level"], api["area"]) == ("WARNING", "api")


def test_model_requests_and_redaction_are_not_labelled_as_exports(log_file: Path) -> None:
    logging.getLogger("app.llm.gateway").warning("Model failed")
    logging.getLogger("app.privacy.detection").warning("Detection slow")

    assert [entry["area"] for entry in entries(log_file)] == ["llm", "llm"]


def test_every_part_of_the_backend_has_an_area() -> None:
    covered = {name for names in AREAS.values() for name in names}

    assert {f"app.{module.name}" for module in iter_modules(app.__path__)} <= covered


def test_a_request_line_is_method_path_and_status_without_the_clients_address(
    log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # uvicorn sets its loggers' level itself when it runs.
    for name in ("uvicorn.access", "uvicorn.error"):
        monkeypatch.setattr(logging.getLogger(name), "level", logging.INFO)
    access = logging.getLogger("uvicorn.access")
    access.info('%s - "%s %s HTTP/%s" %d', "::1:0", "GET", "/api/meetings/abc", "1.1", 200)
    logging.getLogger("uvicorn.error").info(
        '%s - "WebSocket %s" [accepted]', "::1:0", "/api/meetings/abc/transcript/live"
    )

    assert [(e["area"], e["message"]) for e in entries(log_file)] == [
        ("server", "GET /api/meetings/abc 200"),
        ("server", '"WebSocket /api/meetings/abc/transcript/live" [accepted]'),
    ]


def test_a_relative_log_file_is_in_the_repositorys_logs_wherever_the_backend_runs() -> None:
    assert Settings(log_file=Path("logs/backend.log")).log_file == (
        REPOSITORY_ROOT / "logs" / "backend.log"
    )


def test_libraries_log_only_warnings_and_up_and_nothing_is_written_twice(log_file: Path) -> None:
    logging.getLogger("httpx").info("Request sent")
    logging.getLogger("httpx").warning("Retrying")
    logging.getLogger("app.speech.pipeline").warning("Once")

    assert [(e["area"], e["message"]) for e in entries(log_file)] == [
        ("other", "Retrying"),
        ("speech", "Once"),
    ]


def test_configuring_again_replaces_the_handlers_rather_than_adding_more(log_file: Path) -> None:
    configure_logging(Settings(log_file=log_file))

    logging.getLogger("app.recall.client").info("Bot created")

    assert len(entries(log_file)) == 1


def test_uvicorns_console_copies_are_dropped_so_each_entry_is_written_once(tmp_path: Path) -> None:
    console = logging.StreamHandler()
    logging.getLogger("uvicorn.access").addHandler(console)
    try:
        configure_logging(Settings(log_file=tmp_path / "backend.log"))

        assert console not in logging.getLogger("uvicorn.access").handlers
    finally:
        logging.getLogger("uvicorn.access").removeHandler(console)
        reset_logging()


def test_an_entry_is_stamped_in_ist_whatever_the_machines_time_zone(
    log_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = datetime(2026, 11, 20, 10, 4, 23, tzinfo=UTC).timestamp()
    monkeypatch.setattr(time, "time", lambda: created)
    monkeypatch.setattr(time, "time_ns", lambda: int(created * 1e9))
    machine_zone = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time.tzset()
    try:
        logging.getLogger("app.meetings.service").info("Agent joined")
    finally:
        if machine_zone is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = machine_zone
        time.tzset()

    assert log_file.read_text().startswith("20-Nov-2026 03:34:23 PM | INFO")
