"""UploadSizeLimit on its own: big uploads are refused before the route reads them whole."""

import re
from collections.abc import AsyncIterator, Iterator
from functools import partial
from typing import Any, cast

import anyio
import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import HTTPConnection, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from app.api.errors import CANT_CHECK_SIGN_IN
from app.api.upload_limit import UploadSizeLimit
from app.core.config import Settings
from app.core.identity import IdentityUnavailableError
from app.main import create_app

MB = 1024 * 1024


async def read_all(request: Request) -> JSONResponse:
    body = await request.body()
    return JSONResponse({"received": len(body)})


async def signed_in_by_header(connection: HTTPConnection) -> bool:
    return connection.headers.get("authorization") == "yes"


SIGNED_IN = {"authorization": "yes"}


def app_with(route: Any = read_all, *, max_concurrent: int = 4) -> Starlette:
    app = Starlette(
        routes=[
            Route("/upload", route, methods=["POST"]),
            Route("/other", read_all, methods=["POST"]),
        ]
    )
    app.add_middleware(
        UploadSizeLimit,
        max_file_bytes=1 * MB,
        path="/upload",
        signed_in=signed_in_by_header,
        max_concurrent=max_concurrent,
    )
    return app


@pytest.fixture
def client() -> Iterator[httpx.AsyncClient]:
    yield httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_with()), base_url="http://test", headers=SIGNED_IN
    )


async def chunked(size: int) -> AsyncIterator[bytes]:
    for _ in range(size // (64 * 1024)):
        yield b"x" * (64 * 1024)


async def test_an_upload_within_the_limit_reaches_the_route(client: httpx.AsyncClient) -> None:
    response = await client.post("/upload", content=b"x" * MB)

    assert response.json() == {"received": MB}


async def test_a_declared_size_over_the_limit_is_refused_at_once(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/upload", content=b"x" * (3 * MB))

    assert response.status_code == 413
    assert response.json() == {
        "detail": "This file is too large. Files up to 1 MB can be uploaded."
    }


async def test_a_chunked_upload_is_cut_off_once_past_the_limit(client: httpx.AsyncClient) -> None:
    response = await client.post("/upload", content=chunked(3 * MB))

    assert response.status_code == 413


async def test_other_paths_are_not_limited(client: httpx.AsyncClient) -> None:
    response = await client.post("/other", content=b"x" * (3 * MB))

    assert response.json() == {"received": 3 * MB}


async def test_an_upload_from_someone_signed_out_is_refused_before_its_body_is_read() -> None:
    """FastAPI reads a form before it checks who is asking, so the route's own sign-in check
    would come after 50 MB from anyone had arrived."""
    read: list[int] = []

    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(4):
            read.append(1)
            yield b"x" * (64 * 1024)

    signed_out = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_with()), base_url="http://test"
    )
    response = await signed_out.post("/upload", content=chunks())

    assert response.status_code == 401
    assert response.json() == {"detail": "Please sign in to continue."}
    assert len(read) <= 1  # at most what the transport pulled to start the request


async def test_only_a_few_uploads_are_read_at_once_the_rest_wait() -> None:
    inside = 0
    most_inside = 0
    release = anyio.Event()

    async def slow(request: Request) -> JSONResponse:
        nonlocal inside, most_inside
        inside += 1
        most_inside = max(most_inside, inside)
        await release.wait()
        body = await request.body()
        inside -= 1
        return JSONResponse({"received": len(body)})

    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_with(slow, max_concurrent=2)),
        base_url="http://test",
        headers=SIGNED_IN,
    )
    statuses: list[int] = []

    async def post() -> None:
        statuses.append((await client.post("/upload", content=b"x")).status_code)

    async with anyio.create_task_group() as group:
        for _ in range(3):
            group.start_soon(post)
        await anyio.sleep(0.1)
        assert inside == 2
        release.set()

    assert most_inside == 2
    assert statuses == [200, 200, 200]


async def test_an_upload_that_stalls_gives_its_turn_back() -> None:
    async def stalls() -> AsyncIterator[bytes]:
        yield b"x"
        await anyio.sleep_forever()

    app = Starlette(routes=[Route("/upload", read_all, methods=["POST"])])
    app.add_middleware(
        UploadSizeLimit,
        max_file_bytes=1 * MB,
        path="/upload",
        signed_in=signed_in_by_header,
        max_concurrent=1,
        stalled_after_s=0.05,
    )
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=SIGNED_IN
    )

    with anyio.fail_after(5):
        stalled = await client.post("/upload", content=stalls())
        after = await client.post("/upload", content=b"x")

    assert stalled.status_code == 408
    assert after.json() == {"received": 1}


def test_every_upload_route_is_guarded(settings: Settings) -> None:
    app = create_app(settings)
    uploads = [
        path
        for path, operations in app.openapi()["paths"].items()
        if "multipart/form-data"
        in operations.get("post", {}).get("requestBody", {}).get("content", {})
    ]
    guards = [
        cast(str, middleware.kwargs["path"])
        for middleware in app.user_middleware
        if middleware.cls is UploadSizeLimit  # pyright: ignore[reportUnnecessaryComparison]
    ]

    assert len(uploads) == 3
    for path in uploads:
        assert any(re.fullmatch(guard, path) for guard in guards), path


async def test_a_turn_ends_once_the_body_is_in_not_when_the_work_on_it_does() -> None:
    working = 0
    release = anyio.Event()

    async def works_on_it(request: Request) -> JSONResponse:
        nonlocal working
        body = await request.body()
        working += 1
        await release.wait()
        return JSONResponse({"received": len(body)})

    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_with(works_on_it, max_concurrent=1)),
        base_url="http://test",
        headers=SIGNED_IN,
    )

    async with anyio.create_task_group() as group:
        for _ in range(3):
            group.start_soon(partial(client.post, "/upload", content=b"x"))
        with anyio.fail_after(5):
            while working < 3:  # noqa: ASYNC110 - the routes count themselves in
                await anyio.sleep(0.01)
        release.set()


async def test_an_upload_while_clerk_is_down_is_asked_to_try_again() -> None:
    async def unavailable(_connection: HTTPConnection) -> bool:
        raise IdentityUnavailableError("Clerk is down")

    app = Starlette(routes=[Route("/upload", read_all, methods=["POST"])])
    app.add_middleware(
        UploadSizeLimit, max_file_bytes=1 * MB, path="/upload", signed_in=unavailable
    )
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    response = await client.post("/upload", content=b"x")

    assert response.status_code == 503
    assert response.json() == {"detail": CANT_CHECK_SIGN_IN}
