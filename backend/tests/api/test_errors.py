"""Errors reach the user as plain sentences, never as a library's message or a stack trace."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.errors import SOMETHING_WENT_WRONG, unexpected


def test_an_unexpected_error_answers_in_plain_words() -> None:
    app = FastAPI()
    app.add_exception_handler(Exception, unexpected)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("database password rejected")

    response = TestClient(app, raise_server_exceptions=False).get("/boom")

    assert (response.status_code, response.json()) == (500, {"detail": SOMETHING_WENT_WRONG})
