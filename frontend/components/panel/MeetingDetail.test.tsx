import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { MeetingDetail } from "@/components/panel/MeetingDetail";
import { fakeBackend } from "@/test/fake-backend";
import { clerk } from "@/test/fake-clerk";
import { router } from "@/test/fake-router";
import {
  FIRST,
  ID,
  liveSockets,
  MEETING,
  meetingPageRoutes,
  PATH,
  shownUtterances,
  transcriptRoute,
} from "@/test/meeting-page";

const live = liveSockets();

describe("MeetingDetail", () => {
  it("shows the Agent's voice live and mutes it", async () => {
    const requests = fakeBackend(
      meetingPageRoutes({
        [`POST ${PATH}/voice/mute`]: {
          status: 200,
          body: { state: "muted", muted: true },
        },
      }),
    );
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();
    socket.serverSends({ type: "voice", state: "idle" });

    const voice = await screen.findByRole("region", { name: "Voice" });
    expect(within(voice).getByRole("status")).toHaveTextContent("Ready");
    socket.serverSends({ type: "voice", state: "speaking" });
    expect(within(voice).getByRole("status")).toHaveTextContent("Speaking");

    await userEvent.click(within(voice).getByRole("button", { name: "Mute voice" }));

    await waitFor(() => expect(within(voice).getByRole("status")).toHaveTextContent("Muted"));
    expect(requests.at(-1)).toEqual({
      method: "POST",
      path: `${PATH}/voice/mute`,
      body: { muted: true },
    });
  });

  it("dates a meeting once, with the times it ran between", async () => {
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}`]: {
          status: 200,
          body: {
            ...MEETING,
            status: "ended",
            started_at: "2026-12-24T08:57:10Z",
            ended_at: "2026-12-24T09:02:55Z",
          },
        },
      }),
    );
    render(<MeetingDetail meetingId={ID} />);

    const from = await screen.findByText("24-Dec-2026, 2:27 PM");
    expect(from.parentElement).toHaveTextContent("24-Dec-2026, 2:27 PM – 2:32 PM IST");
  });

  it("has no voice card for a meeting without voice, or once it's over", async () => {
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}`]: { status: 200, body: { ...MEETING, status: "ended" } },
      }),
    );
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();
    socket.serverSends({ type: "voice", state: "idle" });

    await screen.findByRole("region", { name: "Details" });
    expect(screen.queryByRole("region", { name: "Voice" })).not.toBeInTheDocument();
  });

  it("reports a response that isn't the shape the frontend expects", async () => {
    fakeBackend({ [`GET ${PATH}`]: { status: 200, body: { id: ID } } });

    render(<MeetingDetail meetingId={ID} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(/something went wrong on our side/i);
  });

  it("stops re-reading a meeting that is gone, and reports a passing failure once", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let reply = { status: 503 };
      const requests = fakeBackend({ [`GET ${PATH}`]: () => reply });
      render(<MeetingDetail meetingId={ID} />);
      const reads = () => requests.filter((r) => r.method === "GET" && r.path === PATH).length;
      await waitFor(() => expect(reads()).toBe(1));

      await vi.advanceTimersByTimeAsync(5_000);
      await waitFor(() => expect(reads()).toBe(2));
      expect(screen.getAllByRole("alert")).toHaveLength(1);

      reply = { status: 404 };
      await vi.advanceTimersByTimeAsync(5_000);
      await waitFor(() => expect(reads()).toBe(3));
      await vi.advanceTimersByTimeAsync(30_000);
      expect(reads()).toBe(3);
    } finally {
      vi.useRealTimers();
    }
  });

  it("sends someone signed out to sign in, and back to this meeting afterwards", async () => {
    window.history.pushState({}, "", `/meetings/${ID}?tab=materials`);
    fakeBackend({ [`GET ${PATH}`]: { status: 401 } });

    render(<MeetingDetail meetingId={ID} />);

    const back = encodeURIComponent(`/meetings/${ID}?tab=materials`);
    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith(`/sign-in?redirect_url=${back}`),
    );
    window.history.pushState({}, "", "/");
  });

  it("links to the meeting's settings and lists every meeting beside it", async () => {
    const other = {
      ...MEETING,
      id: "8c417423-65d5-4f09-b5a5-068ae870d2c2",
      platform: "zoom",
    };
    fakeBackend(
      meetingPageRoutes({
        ["GET /api/meetings"]: { status: 200, body: [MEETING, other] },
      }),
    );

    render(<MeetingDetail meetingId={ID} />);

    expect(await screen.findByRole("link", { name: /settings/i })).toHaveAttribute(
      "href",
      `/meetings/${ID}/settings`,
    );
    const rail = screen.getByRole("navigation", { name: "Your meetings" });
    expect(within(rail).getByRole("link", { name: "Meetings" })).toHaveAttribute("href", "/");
    const current = await within(rail).findByRole("link", { current: "page" });
    expect(current).toHaveAttribute("href", `/meetings/${ID}`);
    expect(current).toHaveTextContent("Live");
    expect(within(rail).getByRole("link", { name: /zoom/i })).toHaveAttribute(
      "href",
      `/meetings/${other.id}`,
    );
  });
});

it("refreshes chat mute across Panels and removes meeting content when access ends", async () => {
  let muted = false;
  fakeBackend(
    meetingPageRoutes({ [`GET ${PATH}/chat`]: () => ({ status: 200, body: { muted } }) }),
  );
  render(<MeetingDetail meetingId={ID} />);
  const socket = await live.subscribed();
  await screen.findByRole("button", { name: "Mute chat answers" });
  muted = true;
  socket.serverSends({ type: "chat_changed" });
  await screen.findByRole("button", { name: "Unmute chat answers" });
  socket.serverCloses(1008);
  await screen.findByText(/can't see this meeting/i);
  expect(screen.queryByRole("region", { name: "Details" })).toBeNull();
  expect(screen.queryByRole("region", { name: "Transcript" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Unmute chat answers" })).toBeNull();
});

it("unmounts the meeting on an HTTP access refusal even with the live socket down", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let visible = true;
  fakeBackend(
    meetingPageRoutes({
      [`GET ${PATH}`]: () => (visible ? { status: 200, body: MEETING } : { status: 404 }),
    }),
  );
  render(<MeetingDetail meetingId={ID} />);
  const socket = await live.connected();
  await screen.findByRole("region", { name: "Details" });
  socket.serverCloses(1006);
  visible = false;
  await vi.advanceTimersByTimeAsync(5000);
  await screen.findByText(/can't see this meeting/i);
  expect(screen.queryByRole("region", { name: "Details" })).toBeNull();
});

it("takes a failure off the page once that read succeeds", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let reads = 0;
  fakeBackend(
    meetingPageRoutes({
      [`GET ${PATH}`]: () => (++reads === 2 ? { status: 503 } : { status: 200, body: MEETING }),
    }),
  );
  render(<MeetingDetail meetingId={ID} />);
  await live.subscribed();
  await screen.findByRole("region", { name: "Details" });

  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(await screen.findByRole("alert")).toBeInTheDocument();

  await act(() => vi.advanceTimersByTimeAsync(5000));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

it("Try again reads what failed again, keeping what was typed", async () => {
  let up = false;
  fakeBackend(
    meetingPageRoutes({
      [`GET ${PATH}/materials`]: () => (up ? { status: 200, body: [] } : { status: 404 }),
    }),
  );
  render(<MeetingDetail meetingId={ID} />);
  await live.subscribed();
  const tryAgain = await screen.findByRole("button", { name: "Try again" });
  await userEvent.click(await screen.findByRole("button", { name: "Ask CoCall" }));
  await userEvent.type(screen.getByLabelText("Your question"), "my long draft");

  up = true;
  await userEvent.click(tryAgain);

  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(screen.getByLabelText("Your question")).toHaveValue("my long draft");
});

it("backs off without giving up when the session couldn't be renewed", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  fakeBackend(meetingPageRoutes());
  render(<MeetingDetail meetingId={ID} />);
  const first = await live.subscribed();
  await screen.findByRole("region", { name: "Details" });
  clerk.getToken.mockRejectedValueOnce(new Error("Clerk offline"));
  vi.spyOn(console, "warn").mockImplementation(() => undefined);

  first.serverCloses(1006);
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(live.all()).toHaveLength(1); // No connection with a session known to be stale.
  await act(() => vi.advanceTimersByTimeAsync(2000));

  await live.subscribed(1);
  expect(screen.queryByText(/can't see this meeting/i)).toBeNull();
});

it("goes to sign-in when the live connection finds the session over", async () => {
  fakeBackend(meetingPageRoutes());
  render(<MeetingDetail meetingId={ID} />);

  (await live.connected()).serverCloses(4401);

  await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/sign-in"));
  expect(screen.queryByText(/can't see this meeting/i)).toBeNull();
});

it("tries again later when the backend asks it to", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  fakeBackend(meetingPageRoutes());
  render(<MeetingDetail meetingId={ID} />);

  (await live.connected()).serverCloses(1013);
  await act(() => vi.advanceTimersByTimeAsync(1000));

  expect(live.all()).toHaveLength(2);
});

it("says when no audio reaches CoCall, rather than Live", async () => {
  fakeBackend(
    meetingPageRoutes({
      [`GET ${PATH}`]: { status: 200, body: { ...MEETING, hearing: false } },
      [`GET ${PATH}/transcript`]: transcriptRoute(FIRST),
    }),
  );
  render(<MeetingDetail meetingId={ID} />);
  await live.subscribed();

  expect(await screen.findByText(/the transcript has stopped/i)).toBeInTheDocument();
  await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text]));
  const transcript = screen.getByRole("region", { name: "Transcript" });
  expect(within(transcript).queryByText("Live")).toBeNull();
  expect(within(transcript).queryByText("Listening…")).toBeNull();
});

describe("when no audio reaches CoCall", () => {
  const deaf = { ...MEETING, hearing: false, client_name: "Acme" };

  it("lets the Owner send it to the same call again, and opens the new meeting", async () => {
    const requests = fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}`]: { status: 200, body: deaf },
        "POST /api/meetings": { status: 201, body: { ...MEETING, id: "new-meeting" } },
      }),
    );
    render(<MeetingDetail meetingId={ID} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send again" }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/meetings/new-meeting"));
    expect(requests.filter(({ method }) => method === "POST")).toEqual([
      {
        method: "POST",
        path: "/api/meetings",
        body: { url: MEETING.url, voice: true, client_name: "Acme" },
      },
    ]);
    expect(screen.getByRole("button", { name: /Sending…/ })).toBeDisabled();
  });

  it("says why it couldn't be sent, and may be tried again", async () => {
    const detail = "CoCall was sent to many meetings this hour.";
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}`]: { status: 200, body: deaf },
        "POST /api/meetings": { status: 429, body: { detail } },
      }),
    );
    render(<MeetingDetail meetingId={ID} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send again" }));

    expect(await screen.findByText(detail)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send again" })).toBeEnabled();
  });

  it("points a Delegate to the Owner, whose Agent it is", async () => {
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}`]: { status: 200, body: { ...deaf, role: "delegate" } },
      }),
    );
    render(<MeetingDetail meetingId={ID} />);

    expect(await screen.findByText(/ask the meeting's Owner/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send again" })).toBeNull();
  });
});

it("says why a meeting failed", async () => {
  const reason = "Nobody let CoCall in.";
  fakeBackend(
    meetingPageRoutes({
      [`GET ${PATH}`]: {
        status: 200,
        body: { ...MEETING, status: "failed", failure_reason: reason },
      },
    }),
  );
  render(<MeetingDetail meetingId={ID} />);

  expect(await screen.findByText(reason)).toBeInTheDocument();
});

it("keeps Our side as marked when a poll from before the change lands after it", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let release = () => {};
  let reads = 0;
  fakeBackend(
    meetingPageRoutes({
      [`GET ${PATH}`]: () => {
        const reply = { status: 200, body: MEETING };
        if (++reads !== 2) return reply;
        return new Promise((resolve) => (release = () => resolve(reply)));
      },
      [`GET ${PATH}/transcript`]: transcriptRoute(FIRST),
      [`PUT ${PATH}/owners-side/${encodeURIComponent(FIRST.speaker_key)}`]: {
        status: 200,
        body: { ...MEETING, owners_side: [FIRST.speaker_key] },
      },
    }),
  );
  render(<MeetingDetail meetingId={ID} />);
  await live.subscribed();
  const side = await screen.findByRole("switch", { name: /speaks for our side/ });
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(reads).toBe(2);
  await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(side);
  await waitFor(() => expect(side).toBeChecked());

  await act(async () => release());
  expect(side).toBeChecked();

  // A read begun after the change is news again: another Panel may have undone it.
  await act(() => vi.advanceTimersByTimeAsync(5000));
  await waitFor(() => expect(side).not.toBeChecked());
});

it("marks the Materials tab when a Material failed", async () => {
  const material = {
    id: "m-1",
    filename: "pricing.pdf",
    uploaded_by: "asha@example.com",
    uploaded_at: "2026-11-20T10:00:00Z",
    sharing: "internal",
    state: "failed",
    failure: "Couldn't read it.",
    retryable: false,
    screened: true,
    left_out: [],
    purge_at: null,
  };
  fakeBackend(meetingPageRoutes({ [`GET ${PATH}/materials`]: { status: 200, body: [material] } }));
  render(<MeetingDetail meetingId={ID} />);

  expect(await screen.findByLabelText("A Material failed")).toBeInTheDocument();
});
