import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { describe, expect, it, vi } from "vitest";

import { MeetingDetail } from "@/components/panel/MeetingDetail";
import { Toaster } from "@/components/ui/sonner";
import { fakeBackend } from "@/test/fake-backend";
import {
  aMaterialFinding,
  aVerdict,
  CORRECTION,
  FIRST,
  ID,
  liveSockets,
  meetingPageRoutes,
  PATH,
  row,
  SECOND,
  shownUtterances,
  THIRD,
  transcriptRoute,
} from "@/test/meeting-page";

const live = liveSockets();

function verdictRoutes(...verdicts: unknown[]) {
  return meetingPageRoutes({
    [`GET ${PATH}/transcript`]: transcriptRoute(FIRST, SECOND),
    [`GET ${PATH}/verdicts`]: { status: 200, body: verdicts },
  });
}

/** The side panel's Corrections tab, where the Corrections card is. */
async function openCorrections(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("tab", { name: /^corrections/i }));
}

describe("Verdicts on the meeting page", () => {
  it("shows a Correction under the line it corrects, with its Citation", async () => {
    fakeBackend(verdictRoutes(CORRECTION));
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    const note = await within(await waitFor(() => row(FIRST.id))).findByRole("note", {
      name: "Correction",
    });
    expect(note).toHaveTextContent(CORRECTION.correction!);
    expect(within(row(SECOND.id)).queryByRole("note")).not.toBeInTheDocument();

    await user.click(within(note).getByText("pricing.pdf"));
    const quote = within(note).getByText("Annual plans: 10% off");
    expect(quote.tagName).toBe("MARK");
    expect(quote.parentElement).toHaveTextContent("Plans and prices. Annual plans: 10% off.");
    const original = within(note).getByRole("link", { name: /open page 3/i });
    expect(original).toHaveAttribute("href", `${PATH}/materials/m-1/file#page=3`);
    expect(original).toHaveAttribute("target", "_blank");
  });

  it("shows a web Citation's page, quote, date and why it's trusted", async () => {
    const web = aVerdict(7, FIRST.id, {
      outcome: "contradicted",
      correction: "The RBI's repo rate is 5.5%.",
      findings: [
        {
          source: "web",
          outcome: "contradicted",
          citation: {
            kind: "web",
            url: "https://rbi.org.in/policy",
            domain: "rbi.org.in",
            title: "Monetary Policy Statement",
            quote: "the policy repo rate at 5.5 per cent",
            published: "06-Jun-2026",
            trust_reason: "The central bank's own site",
          },
          correction: "The RBI's repo rate is 5.5%.",
        },
      ],
    });
    fakeBackend(verdictRoutes(web));
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    const note = await within(await waitFor(() => row(FIRST.id))).findByRole("note");
    await user.click(within(note).getByText("rbi.org.in"));

    const page = within(note).getByRole("link", {
      name: /monetary policy statement/i,
    });
    expect(page).toHaveAttribute("href", "https://rbi.org.in/policy");
    expect(page).toHaveAttribute("rel", "noopener noreferrer");
    expect(note).toHaveTextContent("the policy repo rate at 5.5 per cent");
    expect(note).toHaveTextContent("Dated 06-Jun-2026");
    expect(note).toHaveTextContent("Trusted: The central bank's own site");
  });

  it("shows Conflicting Sources with both Citations and no Correction", async () => {
    const conflict = aVerdict(8, FIRST.id, {
      outcome: "conflicting",
      findings: [
        aMaterialFinding("supported", "Per seat: ₹1,200 a month"),
        {
          source: "web",
          outcome: "contradicted",
          citation: {
            kind: "web",
            url: "https://example.com/pricing",
            domain: "example.com",
            title: "Pricing",
            quote: "₹1,500 a seat",
            published: null,
            trust_reason: "The vendor's own site",
          },
          correction: "It's ₹1,500 a seat.",
        },
      ],
    });
    fakeBackend(verdictRoutes(conflict));
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    const note = await within(await waitFor(() => row(FIRST.id))).findByRole("note", {
      name: "Conflicting Sources",
    });
    expect(within(note).getByText("Per seat: ₹1,200 a month")).toBeVisible();
    expect(within(note).getByRole("link", { name: /pricing/i })).toBeVisible();
    expect(note).toHaveTextContent(
      "The Material and a Trusted Source disagree, so check before relying on either.",
    );
    expect(within(row(FIRST.id)).queryByRole("note", { name: "Correction" })).toBeNull();
    expect(within(row(FIRST.id)).queryByRole("button", { name: /supported/i })).toBeNull();
    expect(screen.getByText(/no corrections\./i)).toBeInTheDocument();
  });

  it("marks a line whose Claims are Supported, opening to their Citations", async () => {
    fakeBackend(verdictRoutes(aVerdict(2, SECOND.id)));
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    const mark = await within(await waitFor(() => row(SECOND.id))).findByRole("button", {
      name: /supported by a source/i,
    });
    expect(within(row(FIRST.id)).queryByRole("button", { name: /supported/i })).toBeNull();
    await user.click(mark);

    const popover = await screen.findByRole("dialog");
    expect(popover).toHaveTextContent("Supported: The per-seat price is twelve hundred rupees");
    expect(popover).toHaveTextContent("pricing.pdf · page 3");
  });

  it("shows the quote when the ✓ is hovered, and hides it once the pointer leaves", async () => {
    fakeBackend(verdictRoutes(aVerdict(2, SECOND.id)));
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    const mark = await within(await waitFor(() => row(SECOND.id))).findByRole("button", {
      name: /supported by a source/i,
    });
    await user.hover(mark);

    const popover = await screen.findByRole("dialog");
    expect(popover).toHaveTextContent("Supported: The per-seat price is twelve hundred rupees");
    // Hovering moves no focus into the card.
    expect(popover.contains(document.activeElement)).toBe(false);
    await user.unhover(mark);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("marks a line ✓ for a Claim borne out even when another Claim on it is corrected", async () => {
    fakeBackend(verdictRoutes(CORRECTION, aVerdict(9, FIRST.id)));
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    const line = await waitFor(() => row(FIRST.id));
    expect(await within(line).findByRole("note", { name: "Correction" })).toBeInTheDocument();
    expect(within(line).getByRole("button", { name: /supported by a source/i })).toBeVisible();
  });

  it("adds live Verdicts once each, keeping one that comes before its Utterance", async () => {
    fakeBackend(verdictRoutes(CORRECTION));
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();
    await waitFor(() => expect(within(row(FIRST.id)).getAllByRole("note")).toHaveLength(1));

    socket.serverSends({ type: "verdict", verdict: CORRECTION });
    const early = aVerdict(3, THIRD.id, {
      outcome: "contradicted",
      correction: "It's ₹1,200.",
    });
    socket.serverSends({ type: "verdict", verdict: early });
    socket.serverSends({ type: "utterance", utterance: THIRD });

    expect(
      await within(await waitFor(() => row(THIRD.id))).findByText("It's ₹1,200."),
    ).toBeInTheDocument();
    expect(within(row(FIRST.id)).getAllByRole("note")).toHaveLength(1);
  });

  it("catches up on Verdicts missed while disconnected", async () => {
    let stored: unknown[] = [];
    fakeBackend({
      ...verdictRoutes(),
      [`GET ${PATH}/verdicts`]: () => ({ status: 200, body: stored }),
    });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);
    const first = await live.subscribed(0);
    await waitFor(() => expect(shownUtterances()).toEqual([FIRST.text, SECOND.text]));

    first.serverCloses(1006);
    stored = [CORRECTION];
    act(() => vi.runOnlyPendingTimers());
    await live.subscribed(1);

    expect(await within(row(FIRST.id)).findByRole("note")).toHaveTextContent(
      CORRECTION.correction!,
    );
  });

  it("drops withdrawn Corrections on reconnect while preserving new live Verdicts", async () => {
    let stored = [CORRECTION];
    fakeBackend({
      ...verdictRoutes(),
      [`GET ${PATH}/verdicts`]: () => ({ status: 200, body: stored }),
    });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<MeetingDetail meetingId={ID} />);
    const first = await live.subscribed(0);
    await waitFor(() => expect(within(row(FIRST.id)).getByRole("note")).toBeVisible());

    first.serverCloses(1006);
    stored = [];
    act(() => vi.runOnlyPendingTimers());
    const next = await live.subscribed(1);
    next.serverSends({
      type: "verdict",
      verdict: { ...CORRECTION, id: 2, utterance_id: SECOND.id },
    });

    await waitFor(() => expect(within(row(FIRST.id)).queryByRole("note")).toBeNull());
    expect(within(row(SECOND.id)).getByRole("note")).toBeVisible();
  });

  it("refreshes Corrections when another Panel removes a source", async () => {
    let stored = [CORRECTION];
    fakeBackend({
      ...verdictRoutes(),
      [`GET ${PATH}/verdicts`]: () => ({ status: 200, body: stored }),
    });
    render(<MeetingDetail meetingId={ID} />);
    const socket = await live.subscribed();
    await waitFor(() => expect(within(row(FIRST.id)).getByRole("note")).toBeVisible());

    stored = [];
    socket.serverSends({ type: "materials_changed" });

    await waitFor(() => expect(within(row(FIRST.id)).queryByRole("note")).toBeNull());
  });

  it("removes a Correction when its Material moves to the Trash while disconnected", async () => {
    const user = userEvent.setup();
    let stored = [CORRECTION];
    fakeBackend({
      ...verdictRoutes(),
      [`GET ${PATH}/verdicts`]: () => ({ status: 200, body: stored }),
      [`GET ${PATH}/materials`]: {
        status: 200,
        body: [
          {
            id: "m-1",
            filename: "pricing.pdf",
            sharing: "internal",
            state: "ready",
            failure: null,
            retryable: false,
            uploaded_by: "asha@example.com",
            uploaded_at: FIRST.started_at,
            purge_at: null,
            screened: true,
            left_out: [],
          },
        ],
      },
      [`DELETE ${PATH}/materials/m-1`]: () => {
        stored = [];
        return { status: 204 };
      },
    });
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();
    await waitFor(() => expect(within(row(FIRST.id)).getByRole("note")).toBeVisible());
    (await live.connected()).serverCloses(1006);
    await user.click(await screen.findByRole("tab", { name: /materials/i }));
    await user.click(await screen.findByRole("button", { name: /delete pricing/i }));
    await user.click(screen.getByRole("button", { name: /move to trash/i }));
    await waitFor(() => expect(within(row(FIRST.id)).queryByRole("note")).toBeNull());
  });

  it("lists Corrections newest first, each jumping to the line it corrects", async () => {
    const later = aVerdict(4, SECOND.id, {
      claim: "Seats cost ₹1,500",
      outcome: "contradicted",
      correction: "The pricing sheet says ₹1,200 a seat.",
    });
    fakeBackend(verdictRoutes(CORRECTION, later, aVerdict(5, SECOND.id)));
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView");
    const user = userEvent.setup();
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();
    await openCorrections(user);

    const card = await screen.findByRole("list", { name: "Corrections" });
    const items = within(card).getAllByRole("button");
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringContaining(later.correction!),
      expect.stringContaining(CORRECTION.correction!),
    ]);
    expect(within(items[0]!).getByText("Ben Cole")).toBeInTheDocument();
    expect(items[0]).toHaveTextContent("“Seats cost ₹1,500”");
    expect(items[0]).toHaveTextContent("pricing.pdf");
    // Each Citation's quote shows, with the Material it's from.
    expect(within(items[1]!).getByTestId("citation-quote")).toHaveTextContent(
      "“Annual plans: 10% off”",
    );

    await user.click(items[1]!);

    expect(scrolled.mock.contexts).toContain(row(FIRST.id));
    expect(row(FIRST.id)).toHaveFocus();
  });

  describe("alerts", () => {
    const LIVE = aVerdict(6, SECOND.id, {
      claim: "Seats cost ₹1,500",
      outcome: "contradicted",
      correction: "The pricing sheet says ₹1,200 a seat.",
    });

    function renderWithToasts() {
      document.title = "Meeting · CoCall";
      render(
        <>
          <MeetingDetail meetingId={ID} />
          <Toaster />
        </>,
      );
    }

    const correctionsCard = () => screen.getByRole("region", { name: "Corrections" });

    it("alerts on a Correction as it lands, and Show jumps to it and marks it read", async () => {
      fakeBackend(verdictRoutes());
      const user = userEvent.setup();
      renderWithToasts();
      const socket = await live.subscribed();
      await screen.findByText(/no corrections\./i);
      // Focus on the tab: Show must still leave it on the line it jumps to.
      await openCorrections(user);

      act(() => socket.serverSends({ type: "verdict", verdict: LIVE }));

      const alert = await screen.findByRole("group", {
        name: "Correction",
      });
      expect(alert).toHaveTextContent(LIVE.correction!);
      expect(alert).toHaveTextContent("Ben Cole said: “Seats cost ₹1,500”");
      expect(within(correctionsCard()).getByText("1 new")).toBeInTheDocument();
      await waitFor(() => expect(document.title).toBe("(1) Meeting · CoCall"));

      await user.click(within(alert).getByRole("button", { name: "Show in Transcript" }));

      expect(row(SECOND.id)).toHaveFocus();
      expect(row(SECOND.id)).toHaveAttribute("data-located");
      expect(within(correctionsCard()).queryByText("1 new")).toBeNull();
      expect(document.title).toBe("Meeting · CoCall");
    });

    it("dismisses a live Correction when a later Verdict supersedes it", async () => {
      fakeBackend(verdictRoutes());
      renderWithToasts();
      const socket = await live.subscribed();
      await screen.findByText(/no corrections\./i);
      socket.serverSends({ type: "verdict", verdict: LIVE });
      const alert = await screen.findByRole("group", { name: "Correction" });

      socket.serverSends({ type: "verdict", verdict: aVerdict(LIVE.id, SECOND.id) });

      await waitFor(() => expect(alert).not.toBeInTheDocument());
      expect(within(row(SECOND.id)).queryByRole("note", { name: "Correction" })).toBeNull();
    });

    it("alerts again, as unread, when a Correction comes to say something else", async () => {
      fakeBackend(verdictRoutes());
      const user = userEvent.setup();
      renderWithToasts();
      const socket = await live.subscribed();
      await screen.findByText(/no corrections\./i);
      socket.serverSends({ type: "verdict", verdict: LIVE });
      await user.click(await screen.findByRole("button", { name: "Show in Transcript" }));
      expect(document.title).toBe("Meeting · CoCall");

      const changed = { ...LIVE, correction: "It is ₹1,250 a seat." };
      socket.serverSends({ type: "verdict", verdict: changed });

      await waitFor(() => expect(document.title).toBe("(1) Meeting · CoCall"));
      await waitFor(() =>
        expect(toast.getToasts().map(({ id }) => id)).toEqual([`correction-${LIVE.id}`]),
      );
      const said = await screen.findAllByRole("group", { name: "Correction" });
      expect(said.at(-1)).toHaveTextContent("It is ₹1,250 a seat.");
    });

    it("replaces what an alert still open says", async () => {
      fakeBackend(verdictRoutes());
      renderWithToasts();
      const socket = await live.subscribed();
      await screen.findByText(/no corrections\./i);
      socket.serverSends({ type: "verdict", verdict: LIVE });
      const alert = await screen.findByRole("group", { name: "Correction" });

      const changed = { ...LIVE, correction: "It is ₹1,250 a seat." };
      socket.serverSends({ type: "verdict", verdict: changed });

      await waitFor(() => expect(alert).toHaveTextContent("It is ₹1,250 a seat."));
      // Past the frame in which a dismissal would have taken effect.
      await act(() => new Promise((resolve) => setTimeout(resolve, 300)));
      expect(toast.getToasts()).toHaveLength(1);
    });

    it("can be used while a dialog is open, which stays open", async () => {
      fakeBackend(verdictRoutes());
      const user = userEvent.setup();
      renderWithToasts();
      const socket = await live.subscribed();
      await user.click(await screen.findByRole("tab", { name: /^artifacts/i }));
      await user.click(screen.getByRole("button", { name: "New" }));
      await screen.findByRole("dialog");
      socket.serverSends({ type: "verdict", verdict: LIVE });
      const dismiss = await waitFor(() => {
        const button = document.querySelector('[data-sonner-toast] [aria-label="Dismiss"]');
        expect(button).not.toBeNull();
        return button!;
      });

      await user.click(dismiss);

      expect(toast.getToasts()).toHaveLength(0);
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    it("closes the Ask sheet covering the line it shows", async () => {
      vi.spyOn(window, "matchMedia").mockImplementation(
        (query) =>
          ({
            matches: false,
            media: query,
            addEventListener() {},
            removeEventListener() {},
          }) as unknown as MediaQueryList,
      );
      fakeBackend(verdictRoutes());
      const user = userEvent.setup();
      renderWithToasts();
      const socket = await live.subscribed();
      await user.click(await screen.findByRole("button", { name: "Ask CoCall" }));
      expect(screen.getByRole("region", { name: "Ask CoCall" })).toBeVisible();
      socket.serverSends({ type: "verdict", verdict: LIVE });

      await user.click(await screen.findByRole("button", { name: "Show in Transcript" }));

      expect(screen.queryByRole("region", { name: "Ask CoCall" })).toBeNull();
      expect(row(SECOND.id)).toHaveAttribute("data-located");
    });

    it("moves only the panel, not the page, to the newest Correction", async () => {
      const scrolled = vi.spyOn(Element.prototype, "scrollIntoView");
      fakeBackend(verdictRoutes(CORRECTION));
      const user = userEvent.setup();
      render(<MeetingDetail meetingId={ID} />);
      const socket = await live.subscribed();
      await openCorrections(user);
      await within(correctionsCard()).findByText(CORRECTION.correction!);
      const panel = screen.getByRole("tabpanel", { name: /^corrections/i });
      panel.scrollTo = vi.fn();
      scrolled.mockClear();

      socket.serverSends({ type: "verdict", verdict: LIVE });

      await waitFor(() => expect(panel.scrollTo).toHaveBeenCalled());
      expect(scrolled).not.toHaveBeenCalled();
    });

    it("still alerts in the Panel where the browser refuses a page's notifications", async () => {
      vi.stubGlobal(
        "Notification",
        class {
          static permission = "granted";
          constructor() {
            throw new TypeError("Illegal constructor");
          }
        },
      );
      window.localStorage.setItem("cocall.desktopAlerts", "on");
      vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
      fakeBackend(verdictRoutes());
      renderWithToasts();
      const socket = await live.subscribed();
      await screen.findByText(/no corrections\./i);

      act(() => socket.serverSends({ type: "verdict", verdict: LIVE }));

      await waitFor(() => expect(document.title).toBe("(1) Meeting · CoCall"));
    });

    it("nudges a reader in another tab with a desktop notification that holds nothing of the Correction", async () => {
      const shown: { title: string; options?: NotificationOptions }[] = [];
      vi.stubGlobal(
        "Notification",
        class {
          static permission = "granted";
          onclick: (() => void) | null = null;
          constructor(title: string, options?: NotificationOptions) {
            shown.push({ title, options });
          }
          close() {}
        },
      );
      window.localStorage.setItem("cocall.desktopAlerts", "on");
      vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
      fakeBackend(verdictRoutes());
      renderWithToasts();
      const socket = await live.subscribed();
      await screen.findByText(/no corrections\./i);

      act(() => socket.serverSends({ type: "verdict", verdict: LIVE }));

      await waitFor(() => expect(shown).toHaveLength(1));
      expect(shown[0]!.title).toBe("CoCall");
      expect(shown[0]!.options?.body).toBe("New correction in your panel");
      const text = `${shown[0]!.title} ${shown[0]!.options?.body}`;
      expect(text).not.toContain(LIVE.claim);
      expect(text).not.toContain(LIVE.correction!);
      expect(text).not.toContain("Ben Cole");
      await waitFor(() => expect(document.title).toBe("(1) Meeting · CoCall"));
    });

    it("sums up Corrections waiting from before in one alert, not one each", async () => {
      fakeBackend(verdictRoutes(CORRECTION, LIVE));
      const user = userEvent.setup();
      renderWithToasts();
      await live.subscribed();
      await openCorrections(user);

      const alerts = await screen.findAllByRole("group", {
        name: "Correction",
      });
      expect(alerts).toHaveLength(1);
      expect(alerts[0]).toHaveTextContent("2 Corrections you haven't seen");
      expect(within(correctionsCard()).getByText("2 new")).toBeInTheDocument();
      expect(screen.getByRole("tab", { name: /^corrections/i })).toHaveTextContent("2");
    });

    it("keeps Corrections read across visits once marked read", async () => {
      fakeBackend(verdictRoutes(CORRECTION, LIVE));
      const user = userEvent.setup();
      const { unmount } = render(<MeetingDetail meetingId={ID} />);
      await live.subscribed();
      await openCorrections(user);
      await user.click(await screen.findByRole("button", { name: /mark all as read/i }));
      expect(within(correctionsCard()).queryByText(/new$/)).toBeNull();
      unmount();

      renderWithToasts();
      await live.subscribed(1);
      await openCorrections(user);

      await within(correctionsCard()).findByText(LIVE.correction!);
      expect(screen.queryByText(/corrections? you haven't seen/i)).toBeNull();
      expect(within(correctionsCard()).queryByText(/new$/)).toBeNull();
    });
  });

  it("says when there are no Corrections", async () => {
    fakeBackend(verdictRoutes(aVerdict(2, SECOND.id)));
    render(<MeetingDetail meetingId={ID} />);
    await live.subscribed();

    expect(
      await screen.findByText(/no corrections\. claims are checked against your materials/i),
    ).toBeInTheDocument();
  });
});
