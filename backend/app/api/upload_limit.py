"""Guards on upload bodies, enforced before and while they arrive.

Starlette spools a whole multipart body to disk before a route sees it, and FastAPI reads a form
before it resolves the route's dependencies, sign-in included. So the route's own checks come
after the bytes are in. This middleware, for upload paths only:
- answers 401 to someone signed out before reading any of the body, and 503 while Clerk can't
  say who they are;
- reads at most `max_concurrent` bodies at once (others wait their turn), so a burst can't fill
  memory and disk. A turn ends once the body is in: the work on it is bounded where it is done,
  so slow files don't keep anyone else from uploading;
- stops reading once the size cap is passed, chunked uploads included, and answers 413;
- gives up on a body that stops arriving, answering 408, so nobody keeps a turn by stalling.

`read_at_most` is the routes' own cap on the file within the body.
"""

import re
from collections.abc import Awaitable, Callable

import anyio
from fastapi import HTTPException, UploadFile, status
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import CANT_CHECK_SIGN_IN, SIGN_IN, too_large
from app.core.identity import IdentityUnavailableError

_MULTIPART_OVERHEAD_BYTES = 1024 * 1024
"""Room for the multipart boundaries and headers around the file itself."""


STALLED = "The upload stopped partway. Please check your connection and try again."


type SignedIn = Callable[[HTTPConnection], Awaitable[bool]]


async def read_at_most(file: UploadFile, max_bytes: int) -> bytes:
    """The uploaded file's content; 413 if it is larger than `max_bytes`."""
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, too_large(max_bytes))
    return content


class _Turn:
    """One body's place among those read at once, given up by whichever task reads the last of
    it, or at the end of the request at the latest."""

    def __init__(self, readers: anyio.CapacityLimiter) -> None:
        self._readers = readers
        self._held = False

    async def begin(self) -> None:
        await self._readers.acquire_on_behalf_of(self)
        self._held = True

    def end(self) -> None:
        if self._held:
            self._held = False
            self._readers.release_on_behalf_of(self)


class UploadSizeLimit:
    def __init__(
        self,
        app: ASGIApp,
        *,
        max_file_bytes: int,
        path: str,
        signed_in: SignedIn,
        max_concurrent: int = 4,
        stalled_after_s: float = 30.0,
    ) -> None:
        """Guards POST bodies to paths matching the regular expression `path`; one is given up
        once nothing of it has come for `stalled_after_s`."""
        self._app = app
        self._max_bytes = max_file_bytes + _MULTIPART_OVERHEAD_BYTES
        self._path = re.compile(path)
        self._detail = too_large(max_file_bytes)
        self._signed_in = signed_in
        self._stalled_after_s = stalled_after_s
        self._readers = anyio.CapacityLimiter(max_concurrent)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or not self._path.fullmatch(scope["path"])
        ):
            await self._app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > self._max_bytes:
            await _refusal(413, self._detail)(scope, receive, send)
            return
        try:
            if not await self._signed_in(HTTPConnection(scope)):
                await _refusal(401, SIGN_IN)(scope, receive, send)
                return
        except IdentityUnavailableError:
            await _refusal(503, CANT_CHECK_SIGN_IN)(scope, receive, send)
            return
        turn = _Turn(self._readers)
        await turn.begin()
        try:
            await self._limited(scope, receive, send, turn)
        finally:
            turn.end()

    async def _limited(self, scope: Scope, receive: Receive, send: Send, turn: _Turn) -> None:
        body = _CappedBody(
            receive,
            send,
            turn,
            max_bytes=self._max_bytes,
            too_large_detail=self._detail,
            stalled_after_s=self._stalled_after_s,
        )
        try:
            await self._app(scope, body.receive, body.send)
        except Exception:
            # The app sees the cut-off as a client that went away (Starlette's ClientDisconnect).
            if body.refusal is None:
                raise
        await body.answer_refusal(scope)


class _CappedBody:
    """One request's body on its way to the app, cut off once it is too large or stalls."""

    def __init__(
        self,
        receive: Receive,
        send: Send,
        turn: _Turn,
        *,
        max_bytes: int,
        too_large_detail: str,
        stalled_after_s: float,
    ) -> None:
        self._receive = receive
        self._send = send
        self._turn = turn
        self._max_bytes = max_bytes
        self._too_large_detail = too_large_detail
        self._stalled_after_s = stalled_after_s
        self._received = 0
        self._whole = False
        self.refusal: tuple[int, str] | None = None
        """Why reading stopped: whatever the app answers then is replaced with this."""

    async def receive(self) -> Message:
        if self.refusal is not None:
            return {"type": "http.disconnect"}
        if self._whole:
            return await self._receive()  # Only the client going away is left to hear of.
        try:
            with anyio.fail_after(self._stalled_after_s):
                message = await self._receive()
        except TimeoutError:
            return self._cut_off(408, STALLED)
        if message["type"] == "http.request":
            return self._counted(message)
        return message

    def _counted(self, message: Message) -> Message:
        self._received += len(message.get("body", b""))
        self._whole = not message.get("more_body", False)
        if self._whole:
            self._turn.end()
        if self._received > self._max_bytes:
            return self._cut_off(413, self._too_large_detail)
        return message

    def _cut_off(self, status_code: int, detail: str) -> Message:
        self.refusal = status_code, detail
        return {"type": "http.disconnect"}

    async def send(self, message: Message) -> None:
        if self.refusal is None:
            await self._send(message)

    async def answer_refusal(self, scope: Scope) -> None:
        """Say why the body was cut off, in place of whatever the app answered."""
        if self.refusal is not None:
            await _refusal(*self.refusal)(scope, self._receive, self._send)


def _refusal(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status)
