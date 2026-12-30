import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, vi } from "vitest";

import type { Finding, Verdict } from "@/lib/api";
import type { Handler } from "@/test/fake-backend";
import { type FakeWebSocket, fakeWebSockets } from "@/test/fake-websocket";

/** Shared setup for tests that render the Companion Panel page (`MeetingDetail`). */

export const ID = "6f1c0d4e-0000-4000-8000-000000000001";
export const PATH = `/api/meetings/${ID}`;

export const MEETING = {
  id: ID,
  platform: "google_meet",
  url: "https://meet.google.com/abc-defg-hij",
  status: "in_call",
  created_at: "2026-11-20T10:00:00Z",
  started_at: "2026-11-20T10:01:00Z",
  ended_at: null,
  role: "owner",
  delegates: [],
  web_checks: true,
  voice: true,
  client_name: null,
  owners_side: [],
  purge_at: null,
  hearing: true,
  failure_reason: null,
};

export function anUtterance(id: number, speaker: string, text: string, second: number) {
  const at = `2026-11-20T10:02:${String(second).padStart(2, "0")}Z`;
  return {
    id,
    speaker,
    speaker_key: `key-${speaker}`,
    text,
    code_mixed_text: text,
    started_at: at,
    ended_at: at,
    language: "en-IN",
    by_agent: false,
  };
}

export const FIRST = anUtterance(1, "Asha Rao", "Haan, pricing pe baat karte hain.", 0);
export const SECOND = anUtterance(2, "Ben Cole", "Sure, what's the per-seat number?", 5);
export const THIRD = anUtterance(3, "Asha Rao", "Twelve hundred rupees.", 9);

export function aMaterialFinding(outcome: Finding["outcome"], quote: string): Finding {
  return {
    source: "materials",
    outcome,
    citation: {
      kind: "material",
      material_id: "m-1",
      filename: "pricing.pdf",
      location: "page 3",
      passage: `Plans and prices. ${quote}. Billed monthly.`,
      quote,
    },
    correction: null,
  };
}

export function aVerdict(
  id: number,
  utteranceId: number,
  overrides: Partial<Verdict> = {},
): Verdict {
  const outcome = overrides.outcome ?? "supported";
  return {
    id,
    utterance_id: utteranceId,
    claim: "The per-seat price is twelve hundred rupees",
    outcome,
    correction: null,
    findings: [
      aMaterialFinding(
        outcome === "contradicted" ? "contradicted" : "supported",
        "Per seat: ₹1,200 a month",
      ),
    ],
    ...overrides,
  };
}

export const CORRECTION = aVerdict(1, FIRST.id, {
  claim: "Annual plans get 20% off",
  outcome: "contradicted",
  correction: "The pricing sheet gives 10% off annual plans, not 20%.",
  findings: [aMaterialFinding("contradicted", "Annual plans: 10% off")],
});

export function transcriptRoute(...utterances: unknown[]) {
  return { status: 200, body: { meeting_id: ID, utterances } };
}

/**
 * Every route the page loads, answering an in-call meeting with nothing in it yet; `overrides`
 * replace or add routes. Unlisted routes are 404, which the page shows as an error.
 */
export function meetingPageRoutes(
  overrides: Record<string, Handler> = {},
): Record<string, Handler> {
  return {
    [`GET ${PATH}`]: { status: 200, body: MEETING },
    [`GET ${PATH}/materials`]: { status: 200, body: [] },
    [`GET ${PATH}/materials/trash`]: { status: 200, body: [] },
    [`GET ${PATH}/artifacts`]: { status: 200, body: [] },
    [`GET ${PATH}/artifacts/trash`]: { status: 200, body: [] },
    [`GET ${PATH}/asks`]: { status: 200, body: { asks: [] } },
    [`GET ${PATH}/verdicts`]: { status: 200, body: [] },
    [`GET ${PATH}/chat`]: { status: 200, body: { muted: false } },
    [`GET ${PATH}/transcript`]: transcriptRoute(),
    ...overrides,
  };
}

export function transcriptItems() {
  return within(screen.getByRole("region", { name: "Transcript" })).queryAllByRole("listitem");
}

export function shownUtterances() {
  return transcriptItems().map((item) => within(item).getByTestId("utterance-text").textContent);
}

/** The row of an Utterance in the Transcript. */
export function row(utteranceId: number): HTMLElement {
  const found = document.getElementById(`utterance-${utteranceId}`);
  if (!found) throw new Error(`No row for Utterance ${utteranceId}`);
  return found;
}

/**
 * Fakes the live Transcript's websockets and clears stored preferences before each test, and
 * restores real timers after. Call once at the top of a test file.
 */
export function liveSockets() {
  let sockets: FakeWebSocket[] = [];
  beforeEach(() => {
    sockets = fakeWebSockets();
    window.localStorage.clear();
  });
  afterEach(() => {
    vi.useRealTimers();
  });
  /** The `index`th socket, once the page has opened it. */
  async function connected(index = 0): Promise<FakeWebSocket> {
    await waitFor(() => expect(sockets.length).toBeGreaterThan(index));
    return sockets[index]!;
  }
  return {
    /** Every socket opened so far, in order. */
    all: () => sockets,
    connected,
    /** The `index`th socket, once the backend has said it's subscribed. */
    async subscribed(index = 0): Promise<FakeWebSocket> {
      const socket = await connected(index);
      socket.serverSends({ type: "subscribed" });
      return socket;
    },
  };
}
