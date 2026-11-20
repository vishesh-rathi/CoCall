class RecallError(Exception):
    """Base class for failures talking to Recall.ai."""


class RecallPayloadError(RecallError):
    """Recall sent a message CoCall doesn't recognise."""


class RecallApiError(RecallError):
    """The Recall REST API answered with an error status."""

    def __init__(self, status_code: int, body: str) -> None:
        super().__init__(f"Recall API returned {status_code}: {body}")
        self.status_code = status_code
        self.body = body


class RecallUnavailableError(RecallError):
    """Recall couldn't be reached at all."""
