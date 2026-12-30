"""Backend logs: one rotating file, written through one handler per part of the codebase.

Each part (api, meetings, speech, ...) has its own handler, which labels its entries with that
part. All of them write through one shared `RotatingFileHandler`, because several handlers
rotating the same file would rename it under each other. An entry is its time, level, part and
message; uvicorn's request lines drop the client's address (always the local frontend proxy).
"""

import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import override

from pydantic import ValidationError

from app.core.config import Settings
from app.core.ist import format_ist

ENTRY_FORMAT = "%(asctime)s | %(levelname)-8s | %(area)-10s | %(message)s"
MAX_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 5

AREAS: dict[str, tuple[str, ...]] = {
    "api": ("app.api", "app.main", "app.providers"),
    "clerk": ("app.clerk",),
    "meetings": ("app.meetings", "app.accounts", "app.bridge"),
    "transcript": ("app.transcript",),
    "materials": ("app.materials", "app.aws"),
    "answers": ("app.answers", "app.invocations"),
    "verifier": ("app.verifier", "app.tinyfish"),
    "speech": ("app.speech", "app.sarvam", "app.ingest"),
    "recall": ("app.recall",),
    "voice": ("app.voice",),
    "export": ("app.export",),
    "llm": ("app.llm", "app.privacy"),
    "artifacts": ("app.artifacts",),
    "core": ("app.core",),
    # uvicorn's own loggers don't propagate, so the server's handler sits on them directly.
    "server": ("uvicorn.error", "uvicorn.access"),
}
"""Which loggers each part's handler sits on; anything else reaches the root's `other`."""

_OTHER_AREA = "other"
_UVICORN_ACCESS = "uvicorn.access"
_CLIENT_PREFIX = "%s - "


class IstFormatter(logging.Formatter):
    """Stamps each entry with its time in IST, whatever the machine's own time zone."""

    @override
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        return format_ist(datetime.fromtimestamp(record.created, UTC))


class _EntryFormatter(IstFormatter):
    """Writes uvicorn's request lines as `GET /path 200`, without the client's address."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        return super().format(_without_client(record))


def _without_client(record: logging.LogRecord) -> logging.LogRecord:
    args = record.args
    if not record.name.startswith("uvicorn") or not isinstance(args, tuple) or not args:
        return record
    if record.name == _UVICORN_ACCESS and len(args) == 5:
        _client, method, path, _http_version, status = args
        return _rewritten(record, "%s %s %s", (method, path, status))
    if isinstance(record.msg, str) and record.msg.startswith(_CLIENT_PREFIX):
        return _rewritten(record, record.msg.removeprefix(_CLIENT_PREFIX), args[1:])
    return record


def _rewritten(record: logging.LogRecord, msg: str, args: tuple[object, ...]) -> logging.LogRecord:
    copy = logging.makeLogRecord(record.__dict__)
    copy.msg, copy.args = msg, args
    return copy


class _AreaHandler(logging.Handler):
    """One part of the codebase's handler: labels each entry with the part, then writes it to
    the shared file."""

    def __init__(self, area: str, file: logging.Handler) -> None:
        super().__init__()
        self.area = area
        self.file = file

    @override
    def emit(self, record: logging.LogRecord) -> None:
        record.area = self.area
        self.file.handle(record)


class _NotInAnyArea(logging.Filter):
    """Keeps the root's handler to what no part's handler already wrote, so nothing is logged
    twice when the app's loggers propagate."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        return not any(
            record.name == name or record.name.startswith(name + ".")
            for names in AREAS.values()
            for name in names
        )


_UVICORN_CONSOLE = ("uvicorn", "uvicorn.error", "uvicorn.access")


def configure_logging(settings: Settings) -> Path:
    """Sends the backend's logs to `settings.log_file`, rotated in place; safe to call again.

    Returns the log file's path.
    """
    log_file = settings.log_file.expanduser().resolve()
    log_file.parent.mkdir(parents=True, exist_ok=True)
    reset_logging()

    file = RotatingFileHandler(
        log_file, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
    )
    file.setFormatter(_EntryFormatter(ENTRY_FORMAT))

    logging.getLogger("app").setLevel(settings.log_level)
    for area, logger_names in AREAS.items():
        handler = _AreaHandler(area, file)
        for name in logger_names:
            logging.getLogger(name).addHandler(handler)

    # uvicorn configured its own console handlers before loading the app; the file has every
    # entry already, and in dev the console goes to the same file, so they'd write each twice.
    for name in _UVICORN_CONSOLE:
        logger = logging.getLogger(name)
        for handler in [h for h in logger.handlers if not isinstance(h, _AreaHandler)]:
            logger.removeHandler(handler)

    other = _AreaHandler(_OTHER_AREA, file)
    other.setLevel(logging.WARNING)
    other.addFilter(_NotInAnyArea())
    logging.getLogger().addHandler(other)
    return log_file


def reset_logging() -> None:
    """Takes the handlers `configure_logging` added back off, and closes the file."""
    names = ["", *(name for names in AREAS.values() for name in names)]
    files: set[logging.Handler] = set()
    for name in names:
        logger = logging.getLogger(name)
        for handler in [h for h in logger.handlers if isinstance(h, _AreaHandler)]:
            logger.removeHandler(handler)
            files.add(handler.file)
    for file in files:
        file.close()
    logging.getLogger("app").setLevel(logging.NOTSET)


def shape_of(error: ValidationError) -> str:
    """Where a payload failed validation and why, never its values: pydantic's own message
    quotes the input, which may be what someone said, typed or shared."""
    return "; ".join(
        f"{'.'.join(map(str, problem['loc'])) or '(root)'}: {problem['type']}"
        for problem in error.errors(include_input=False, include_url=False)
    )
