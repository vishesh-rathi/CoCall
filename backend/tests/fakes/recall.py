"""Recall's bot endpoints (`recall.RecallClient`'s HTTP API), faked with respx."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import httpx
import respx


@dataclass
class FakeBots:
    """Every bot sent is kept with its create request. Each reports the status codes a test
    gives it in `codes`, or else `codes_for_new_bots`; `times` says when a code happened, by
    Recall's clock. Any status but the usual one in `create_status`, `leave_status` or
    `report_status` makes Recall refuse."""

    codes_for_new_bots: list[str] = field(default_factory=list[str])
    bodies: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    codes: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    times: dict[str, str] = field(default_factory=dict[str, str])
    sub_codes: dict[str, str] = field(default_factory=dict[str, str])
    left: list[str] = field(default_factory=list[str])
    create_status: int = 201
    leave_status: int = 200
    report_status: int = 200

    def last(self) -> tuple[str, dict[str, Any]]:
        """The id and create request of the bot sent last."""
        return list(self.bodies.items())[-1]

    def ingest_path(self, bot_id: str | None = None) -> str:
        """The app path the bot (by default the last) streams the meeting to."""
        body = self.bodies[bot_id] if bot_id else self.last()[1]
        url: str = body["recording_config"]["realtime_endpoints"][0]["url"]
        return "/recall/realtime/" + url.rsplit("/", 1)[1]

    def create(self, request: httpx.Request) -> httpx.Response:
        if self.create_status != 201:
            return httpx.Response(self.create_status, text="refused")
        bot_id = str(uuid4())
        self.bodies[bot_id] = json.loads(request.content)
        return httpx.Response(201, json={"id": bot_id, "status_changes": []})

    def find(self, request: httpx.Request) -> httpx.Response:
        wanted = request.url.params["metadata__meeting_id"]
        sent = {body["metadata"]["meeting_id"]: id for id, body in self.bodies.items()}
        found = [{"id": sent[wanted], "metadata": {"meeting_id": wanted}}] if wanted in sent else []
        return httpx.Response(200, json={"next": None, "previous": None, "results": found})

    def report(self, _request: httpx.Request, bot_id: str) -> httpx.Response:
        if self.report_status != 200:
            return httpx.Response(self.report_status, text="unavailable")
        changes = [
            {
                "code": code,
                "sub_code": self.sub_codes.get(code),
                "created_at": self.times.get(code),
            }
            for code in self.codes.get(bot_id, self.codes_for_new_bots)
        ]
        return httpx.Response(200, json={"id": bot_id, "status_changes": changes})

    def leave(self, _request: httpx.Request, bot_id: str) -> httpx.Response:
        if self.leave_status != 200:
            return httpx.Response(self.leave_status, text="refused")
        self.left.append(bot_id)
        return httpx.Response(200, json={})


@contextmanager
def recall_serving(bots: FakeBots, base_url: str) -> Generator[respx.MockRouter]:
    """Recall at `base_url` answering from `bots`, its routes named `create`, `find`, `report` and
    `leave`."""
    with respx.mock(base_url=base_url, assert_all_called=False) as recall:
        recall.post("/bot/", name="create").mock(side_effect=bots.create)
        recall.get(url__regex=r"/bot/\?", name="find").mock(side_effect=bots.find)
        recall.get(path__regex=r"/bot/(?P<bot_id>[^/]+)/$", name="report").mock(
            side_effect=bots.report
        )
        recall.post(path__regex=r"/bot/(?P<bot_id>[^/]+)/leave_call/$", name="leave").mock(
            side_effect=bots.leave
        )
        yield recall
