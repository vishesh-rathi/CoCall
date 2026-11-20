import { render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MeetingDetail } from "@/components/MeetingDetail";
import { fakeBackend } from "@/test/fake-backend";
import { type FakeWebSocket, fakeWebSockets } from "@/test/fake-websocket";

const router = { replace: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const ID = "6f1c0d4e-0000-4000-8000-000000000001";
const PATH = `/api/meetings/${ID}`;

const MEETING = {
  id: ID,
  platform: "google_meet",
  url: "https://meet.google.com/abc-defg-hij",
  status: "in_call",
  created_at: "2026-11-20T10:00:00Z",
  started_at: "2026-11-20T10:01:00Z",
  ended_at: null,
  role: "owner",
  delegates: [],
};

function anUtterance(id: number, speaker: string, text: string, second: number) {
  const at = `2026-11-20T10:02:${String(second).padStart(2, "0")}Z`;
  return { id, speaker, text, started_at: at, ended_at: at, language: "en-IN" };
}

const FIRST = anUtterance(1, "Asha Rao", "Haan, pricing pe baat karte hain.", 0);
const SECOND = anUtterance(2, "Ben Cole", "Sure, what's the per-seat number?", 5);
const THIRD = anUtterance(3, "Asha Rao", "Twelve hundred rupees.", 9);

function transcriptRoute(...utterances: unknown[]) {
  return { status: 200, body: { meeting_id: ID, utterances } };
}

function shownUtterances() {
  return screen
    .queryAllByRole("listitem")
    .map((item) => within(item).getByTestId("utterance-text").textContent);
}

let sockets: FakeWebSocket[];

beforeEach(() => {
  router.replace.mockReset();
  sockets = fakeWebSockets();
});

async function connected(index = 0): Promise<FakeWebSocket> {
  await waitFor(() => expect(sockets.length).toBeGreaterThan(index));
  return sockets[index]!;
}

describe("MeetingDetail", () => {
  it("shows the Transcript so far with speaker, time and text once subscribed", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: MEETING },
      [`GET ${PATH}/transcript`]: transcriptRoute(FIRST, SECOND),
    });
    render(<MeetingDetail meetingId={ID} />);

    const socket = await connected();
    expect(socket.url).toBe(`ws://localhost:3000${PATH}/transcript/live`);
    socket.serverSends({ type: "subscribed" });

    const items = await screen.findAllByRole("listitem");
    expect(within(items[0]!).getByText("Asha Rao")).toBeInTheDocument();
    expect(within(items[0]!).getByText(FIRST.text)).toBeInTheDocument();
    expect(items[0]!.querySelector("time")).toHaveAttribute("dateTime", FIRST.started_at);
    expect(within(items[1]!).getByText("Ben Cole")).toBeInTheDocument();
    expect(screen.getByText(MEETING.url)).toBeInTheDocument();
  });

  it("adds each Utterance as it arrives, showing one that is also stored only once", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: MEETING },
      [`GET ${PATH}/transcript`]: transcriptRoute(FIRST, SECOND),
    });
    render(<MeetingDetail meetingId={ID} />);
    const socket = await connected();

    socket.serverSends({ type: "subscribed" });
    socket.serverSends({ type: "utterance", utterance: SECOND });
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text, SECOND.text]));
    socket.serverSends({ type: "utterance", utterance: THIRD });

    await waitFor(() =>
      expect(shownUtterances()).toEqual([FIRST.text, SECOND.text, THIRD.text]),
    );
  });

  it("reconnects after a dropped connection and catches up on what it missed", async () => {
    let stored = [FIRST];
    fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: MEETING },
      [`GET ${PATH}/transcript`]: () => transcriptRoute(...stored),
    });
    render(<MeetingDetail meetingId={ID} reconnectDelayMs={0} />);
    const first = await connected(0);
    first.serverSends({ type: "subscribed" });
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text]));

    first.serverCloses(1006);
    stored = [FIRST, SECOND, THIRD];
    const second = await connected(1);
    second.serverSends({ type: "subscribed" });

    await waitFor(() =>
      expect(shownUtterances()).toEqual([FIRST.text, SECOND.text, THIRD.text]),
    );
  });

  it("says so, and stops trying, when the backend refuses the live Transcript", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 404, body: { detail: "No such meeting" } },
    });
    render(<MeetingDetail meetingId={ID} reconnectDelayMs={0} />);
    const socket = await connected();

    socket.serverCloses(1008);

    expect(await screen.findByText(/can't see this meeting/i)).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(sockets).toHaveLength(1);
  });

  it("sends someone who isn't signed in to the sign-in page", async () => {
    fakeBackend({ [`GET ${PATH}`]: { status: 401 } });

    render(<MeetingDetail meetingId={ID} />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/sign-in"));
  });

  it("links to the meeting's settings and back to all meetings", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 200, body: MEETING },
      [`GET ${PATH}/transcript`]: transcriptRoute(),
    });

    render(<MeetingDetail meetingId={ID} />);

    expect(await screen.findByRole("link", { name: /settings/i })).toHaveAttribute(
      "href",
      `/meetings/${ID}/settings`,
    );
    expect(screen.getByRole("link", { name: /all meetings/i })).toHaveAttribute("href", "/");
  });
});
