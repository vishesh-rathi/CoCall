import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { describe, expect, it, vi } from "vitest";

import { MeetingDetail } from "@/components/panel/MeetingDetail";
import { LiveTranscript } from "@/components/transcript/LiveTranscript";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Utterance, Verdict } from "@/lib/api";
import * as time from "@/lib/time";
import { fakeBackend } from "@/test/fake-backend";
import {
  anUtterance,
  CORRECTION,
  FIRST,
  ID,
  liveSockets,
  MEETING,
  meetingPageRoutes,
  PATH,
  SECOND,
  shownUtterances,
  THIRD,
  transcriptItems,
  transcriptRoute,
} from "@/test/meeting-page";

const live = liveSockets();

function withTranscript(...utterances: unknown[]) {
  return meetingPageRoutes({ [`GET ${PATH}/transcript`]: transcriptRoute(...utterances) });
}

describe("The live Transcript on the meeting page", () => {
  it("shows the Transcript so far with speaker, time and text once subscribed", async () => {
    fakeBackend(withTranscript(FIRST, SECOND));
    render(<MeetingDetail meetingId={ID} />);

    const socket = await live.connected();
    expect(socket.url).toBe(`ws://localhost:3000${PATH}/transcript/live`);
    socket.serverSends({ type: "subscribed" });

    await waitFor(() => expect(transcriptItems()).toHaveLength(2));
    const items = transcriptItems();
    expect(within(items[0]!).getByText("Asha Rao")).toBeInTheDocument();
    expect(within(items[0]!).getByText(FIRST.text)).toBeInTheDocument();
    expect(items[0]!.querySelector("time")).toHaveAttribute("dateTime", FIRST.started_at);
    expect(items[0]!.querySelector("time")).toHaveTextContent(/^03:32:00 PM$/);
    expect(items[0]!.querySelector("time")).toHaveAttribute("title", "20-Nov-2026 03:32:00 PM IST");
    expect(screen.getByRole("separator", { name: "Friday, 20-Nov-2026" })).toBeInTheDocument();
    expect(within(items[1]!).getByText("Ben Cole")).toBeInTheDocument();
    expect(
      await screen.findByRole("link", {
        name: /meet\.google\.com\/abc-defg-hij/,
      }),
    ).toHaveAttribute("href", MEETING.url);
  });

  it("marks the Agent's answer that someone cut off as interrupted", async () => {
    const cut = {
      ...anUtterance(5, "CoCall", "Delivery is on the—", 7),
      by_agent: true,
    };
    const whole = {
      ...anUtterance(6, "CoCall", "Payment is on receipt.", 20),
      by_agent: true,
    };
    fakeBackend(withTranscript(cut, SECOND, whole));
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    await waitFor(() => expect(transcriptItems()).toHaveLength(3));
    const line = (text: string) => screen.getByText(text).closest("li")!;
    expect(line(cut.text)).toHaveTextContent("Delivery is on the—(interrupted)");
    expect(line(whole.text)).not.toHaveTextContent("(interrupted)");
    expect(line(SECOND.text)).not.toHaveTextContent("(interrupted)");
  });

  it("copies a line when it's clicked, without outlining it", async () => {
    fakeBackend(withTranscript(FIRST, SECOND));
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    await user.click(await screen.findByText(FIRST.text));

    expect(await navigator.clipboard.readText()).toBe(FIRST.text);
    const line = screen.getByText(FIRST.text).closest("li")!;
    expect(line).not.toHaveAttribute("data-located");
  });

  it("shows one speaker's consecutive Utterances under their name once", async () => {
    const again = anUtterance(4, "Asha Rao", "Aur annual pe 10% off.", 3);
    fakeBackend(withTranscript(FIRST, again));
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    await waitFor(() => expect(transcriptItems()).toHaveLength(2));
    const [first, second] = transcriptItems();
    expect(within(first!).getByText("Asha Rao")).toBeInTheDocument();
    expect(within(second!).queryByText("Asha Rao")).not.toBeInTheDocument();
    expect(second!.querySelector("time")).toHaveAttribute("dateTime", again.started_at);
  });

  it("shows the Agent's spoken answer as the Agent's, apart from the participants", async () => {
    const answer = {
      ...anUtterance(4, "CoCall", "Delivery is in two weeks.", 7),
      by_agent: true,
    };
    fakeBackend(withTranscript(FIRST));
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text]));

    socket.serverSends({ type: "utterance", utterance: answer });

    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text, answer.text]));
    const [participant, agent] = screen.getAllByRole("group", {
      name: /^Said by /,
    });
    expect(agent).toHaveAccessibleName("Said by CoCall, the Agent");
    expect(within(agent!).getByText("CoCall")).toBeInTheDocument();
    expect(within(agent!).getByText("Agent")).toBeInTheDocument();
    expect(participant).toHaveAccessibleName("Said by Asha Rao");
    expect(within(participant!).queryByText("Agent")).not.toBeInTheDocument();
  });

  it("switches the Transcript between native and code-mixed script", async () => {
    const hindi = {
      ...anUtterance(5, "Asha Rao", "ये testing के लिए है।", 0),
      code_mixed_text: "Ye testing ke liye hai.",
      language: "hi-IN",
    };
    fakeBackend(withTranscript(hindi));
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();
    await waitFor(() => expect(shownUtterances()).toEqual([hindi.text]));

    await user.click(screen.getByRole("radio", { name: "Code-mixed" }));
    expect(shownUtterances()).toEqual([hindi.code_mixed_text]);

    await user.click(screen.getByRole("radio", { name: "Native" }));
    expect(shownUtterances()).toEqual([hindi.text]);
  });

  it("adds each Utterance as it arrives, showing one that is also stored only once", async () => {
    fakeBackend(withTranscript(FIRST, SECOND));
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();
    socket.serverSends({ type: "utterance", utterance: SECOND });
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text, SECOND.text]));
    socket.serverSends({ type: "utterance", utterance: THIRD });

    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text, SECOND.text, THIRD.text]));
  });

  it("ignores live messages it doesn't understand", async () => {
    fakeBackend(meetingPageRoutes());
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();

    socket.serverSends({
      type: "utterance",
      utterance: { id: "not-a-number" },
    });
    socket.serverSends({ type: "something-new" });
    socket.serverSends({ type: "utterance", utterance: SECOND });

    await waitFor(() => expect(shownUtterances()).toEqual([SECOND.text]));
  });

  it("reconnects after a dropped connection and catches up on what it missed", async () => {
    let stored = [FIRST];
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}/transcript`]: () => transcriptRoute(...stored),
      }),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);
    const first = await live.subscribed(0);
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text]));

    first.serverCloses(1006);
    stored = [FIRST, SECOND, THIRD];
    act(() => vi.runOnlyPendingTimers());
    await live.subscribed(1);

    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text, SECOND.text, THIRD.text]));
  });

  it("waits longer after each failed connection, and starts over once one subscribes", async () => {
    fakeBackend(withTranscript(FIRST));
    vi.spyOn(Math, "random").mockReturnValue(0.999); // the longest wait of each attempt
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);
    const waits: number[] = [];
    for (let attempt = 0; attempt < 4; attempt++) {
      const socket = await live.connected(attempt);
      socket.serverCloses(1006);
      let waited = 0;
      while (live.all().length === attempt + 1) {
        await act(() => vi.advanceTimersByTimeAsync(250));
        waited += 250;
        if (waited > 60_000) throw new Error("never reconnected");
      }
      waits.push(waited);
    }
    expect(waits).toEqual([1000, 2000, 4000, 8000]);

    const fifth = await live.subscribed(4);
    fifth.serverCloses(1006);
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(live.all()).toHaveLength(6);
  });

  it("says so, and stops trying, when the backend refuses the live Transcript", async () => {
    fakeBackend({
      [`GET ${PATH}`]: { status: 404, body: { detail: "No such meeting" } },
    });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.connected();

    socket.serverCloses(1008);

    expect(await screen.findByText(/can't see this meeting/i)).toBeInTheDocument();
    act(() => vi.runOnlyPendingTimers());
    expect(live.all()).toHaveLength(1);
  });
});

describe("when the connection or a read fails", () => {
  it("reads the Transcript again after a failed read, and still announces Corrections", async () => {
    let reads = 0;
    fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}/transcript`]: () =>
          ++reads === 1 ? { status: 503 } : transcriptRoute(FIRST),
        [`GET ${PATH}/verdicts`]: () => (reads === 1 ? { status: 503 } : { status: 200, body: [] }),
      }),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();
    socket.serverSends({ type: "utterance", utterance: SECOND });
    await screen.findByRole("alert");

    await act(() => vi.advanceTimersByTimeAsync(3000));

    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text, SECOND.text]));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(live.all()).toHaveLength(1);
    socket.serverSends({ type: "verdict", verdict: { ...CORRECTION, utterance_id: SECOND.id } });
    await waitFor(() => expect(toast.getToasts()).toHaveLength(1));
  });

  it("shows an ended meeting's Transcript where websockets are blocked", async () => {
    const requests = fakeBackend(
      meetingPageRoutes({
        [`GET ${PATH}`]: { status: 200, body: { ...MEETING, status: "ended" } },
        [`GET ${PATH}/transcript`]: transcriptRoute(FIRST),
      }),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);

    (await live.connected()).serverCloses(1006);

    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text]));
    expect(screen.queryByText("Reconnecting")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(requests.filter((r) => r.path.endsWith("/transcript"))).toHaveLength(1);
  });

  it("keeps a live meeting up to date over HTTP meanwhile, saying it's reconnecting", async () => {
    let stored = [FIRST];
    fakeBackend(
      meetingPageRoutes({ [`GET ${PATH}/transcript`]: () => transcriptRoute(...stored) }),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);
    // It never opens or closes: a proxy that swallows it.
    await live.connected();
    await act(() => vi.advanceTimersByTimeAsync(15_000));
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text]));
    expect(screen.getByText("Reconnecting")).toBeInTheDocument();
    expect(screen.queryByText("Listening…")).toBeNull();

    stored = [FIRST, SECOND];
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text, SECOND.text]));

    live.all().at(-1)!.serverSends({ type: "subscribed" });
    await waitFor(() => expect(screen.queryByText("Reconnecting")).toBeNull());
    expect(screen.getByText("Listening…")).toBeInTheDocument();
  });

  async function subscribed() {
    fakeBackend(withTranscript(FIRST));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text]));
    return socket;
  }

  it("replaces a connection gone silent after it began pinging", async () => {
    const socket = await subscribed();
    socket.serverSends({ type: "ping" });
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    socket.serverSends({ type: "ping" });
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(live.all()).toHaveLength(1);

    await act(() => vi.advanceTimersByTimeAsync(11_500));

    expect(live.all()).toHaveLength(2);
  });

  it("leaves a quiet connection alone when the backend sends no pings", async () => {
    await subscribed();

    await act(() => vi.advanceTimersByTimeAsync(300_000));

    expect(live.all()).toHaveLength(1);
  });

  it("reconnects at once when back online, or back on screen while waiting", async () => {
    const socket = await subscribed();
    await act(async () => void fireEvent(window, new Event("online")));
    expect(live.all()).toHaveLength(2);
    socket.serverCloses(1006); // The old one closing late changes nothing.

    vi.spyOn(Math, "random").mockReturnValue(0.999);
    live.all()[1]!.serverCloses(1006);
    await act(async () => void fireEvent(document, new Event("visibilitychange")));
    expect(live.all()).toHaveLength(3);
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(live.all()).toHaveLength(3);
  });
});

describe("LiveTranscript", () => {
  const show = (utterances: Utterance[], verdicts: Verdict[] = NONE) => (
    <TooltipProvider>
      <LiveTranscript
        meetingId={ID}
        utterances={utterances}
        verdicts={verdicts}
        loaded
        status="in_call"
        script="native"
        onScriptChange={ignore}
      />
    </TooltipProvider>
  );
  const NONE: Verdict[] = [];
  const ignore = () => undefined;

  /** Puts the end of the list `top` pixels down the window; `scrolls` says the page reports it. */
  function endAt(top: number, { scrolls = true } = {}) {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ top } as DOMRect);
    if (scrolls) fireEvent.scroll(window);
  }
  const jump = () => screen.queryByRole("button", { name: /jump to latest/i });

  it("follows new lines only while its end is in view", () => {
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(ignore);
    const { rerender } = render(show([FIRST]));

    endAt(window.innerHeight + 900);
    scrolled.mockClear();
    rerender(show([FIRST, SECOND]));
    expect(scrolled).not.toHaveBeenCalled();
    expect(jump()).toBeInTheDocument();

    endAt(400);
    expect(jump()).toBeNull();
    scrolled.mockClear();
    rerender(show([FIRST, SECOND, THIRD]));
    expect(scrolled).toHaveBeenCalled();
  });

  it("leaves a reader who scrolled past it alone, even before the page reports the scroll", () => {
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(ignore);
    const { rerender } = render(show([FIRST]));
    endAt(400);
    scrolled.mockClear();

    endAt(-900, { scrolls: false });
    rerender(show([FIRST, SECOND]));
    expect(scrolled).not.toHaveBeenCalled();

    endAt(-900);
    expect(jump()).toBeNull();
  });

  it("leaves a reader who jumped back from below it alone, before the scroll is reported", () => {
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(ignore);
    const scrollBy = vi.spyOn(window, "scrollBy").mockImplementation(ignore);
    const { rerender } = render(show([FIRST]));
    vi.stubGlobal("scrollY", 4000);
    endAt(-200);
    scrolled.mockClear();

    vi.stubGlobal("scrollY", 1000);
    endAt(2890, { scrolls: false }); // 3,000 scrolled back, and 90 for the new line.
    rerender(show([FIRST, SECOND]));
    expect(scrolled).not.toHaveBeenCalled();
    expect(scrollBy).not.toHaveBeenCalled();
  });

  it("keeps what's under it in place as lines arrive, once the page is scrolled", () => {
    vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(ignore);
    const scrollBy = vi.spyOn(window, "scrollBy").mockImplementation(ignore);
    const { rerender } = render(show([FIRST]));

    endAt(300);
    endAt(390, { scrolls: false });
    rerender(show([FIRST, SECOND]));
    expect(scrollBy).not.toHaveBeenCalled(); // At the top of the page the list grows downwards.

    vi.stubGlobal("scrollY", 500);
    endAt(300);
    endAt(390, { scrolls: false });
    rerender(show([FIRST, SECOND, THIRD]));
    expect(scrollBy).toHaveBeenCalledExactlyOnceWith(0, 90);

    endAt(-200); // Scrolled past it, reading what's under it.
    endAt(-110, { scrolls: false });
    rerender(show([FIRST, SECOND, THIRD, { ...THIRD, id: 4 }]));
    expect(scrollBy).toHaveBeenCalledTimes(2);
  });

  it("draws only the turn a new line or Verdict is in, however long the meeting", () => {
    const many = Array.from({ length: 200 }, (_, n) =>
      anUtterance(n + 1, `Speaker ${n % 2}`, `Line ${n}`, n % 60),
    );
    const { rerender } = render(show(many));
    const drawn = vi.spyOn(time, "formatIstTime");

    rerender(show([...many]));
    expect(drawn).not.toHaveBeenCalled();

    rerender(show([...many, anUtterance(900, "Speaker 1", "One more", 59)]));
    // The new line, and the one heading the turn it joins.
    expect(drawn.mock.calls.length).toBeLessThanOrEqual(2);

    drawn.mockClear();
    rerender(show([...many], [{ ...CORRECTION, utterance_id: 7 }]));
    expect(drawn.mock.calls.length).toBeLessThanOrEqual(2);
  });
});
