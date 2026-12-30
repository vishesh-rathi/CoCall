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
"""

import re
from collections.abc import Awaitable, Callable

import anyio
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import CANT_CHECK_SIGN_IN, SIGN_IN, too_large
from app.core.identity import IdentityUnavailableError

_MULTIPART_OVERHEAD_BYTES = 1024 * 1024
"""Room for the multipart boundaries and headers around the file itself."""


STALLED = "The upload stopped partway. Please check your connection and try again."


type SignedIn = Callable[[HTTPConnection], Awaitable[bool]]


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
        received = 0
        whole = False
        refusal: tuple[int, str] | None = None
        """Why reading stopped: whatever the app answers then is replaced with this."""
        answered = False

        async def limited_receive() -> Message:
            nonlocal received, whole, refusal
            if refusal is not None:
                return {"type": "http.disconnect"}
            if whole:
                return await receive()  # Only the client going away is left to hear of.
            try:
                with anyio.fail_after(self._stalled_after_s):
                    message = await receive()
            except TimeoutError:
                refusal = 408, STALLED
                return {"type": "http.disconnect"}
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                whole = not message.get("more_body", False)
                if whole:
                    turn.end()
                if received > self._max_bytes:
                    refusal = 413, self._detail
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal answered
            if refusal is None:
                await send(message)
            elif not answered:
                answered = True
                await _refusal(*refusal)(scope, receive, send)

        try:
            await self._app(scope, limited_receive, guarded_send)
        except Exception:
            # The app sees the cut-off as a client that went away (Starlette's ClientDisconnect).
            if refusal is None:
                raise
        if refusal is not None and not answered:
            await _refusal(*refusal)(scope, receive, send)


def _refusal(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status)
