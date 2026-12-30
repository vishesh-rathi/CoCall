from http import HTTPStatus

from app.bridge import AgentNotSentError, BridgeError, UnreadableMessageError


class RecallError(BridgeError):
    """Base class for failures talking to Recall.ai."""


class RecallPayloadError(RecallError, UnreadableMessageError):
    """Recall sent a message CoCall doesn't recognise."""


class RecallApiError(RecallError):
    """The Recall REST API answered with an error status."""

    def __init__(self, status_code: int, body: str) -> None:
        super().__init__(f"Recall API returned {status_code}: {body}")
        self.status_code = status_code
        self.body = body


class RecallRefusedError(RecallApiError, AgentNotSentError):
    """Recall refused to create a bot, so there is none."""

    def __init__(self, status_code: int, body: str) -> None:
        super().__init__(status_code, body)
        self.bad_link = status_code == HTTPStatus.BAD_REQUEST


class RecallUnavailableError(RecallError):
    """Recall couldn't be reached at all."""
