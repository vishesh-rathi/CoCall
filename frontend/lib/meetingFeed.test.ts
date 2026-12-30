import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createMeetingFeed } from "@/lib/meetingFeed";
import { fakeBackend, type Handler } from "@/test/fake-backend";
import { CORRECTION, FIRST, ID, liveSockets, PATH, transcriptRoute } from "@/test/meeting-page";

const live = liveSockets();
const closing: (() => void)[] = [];
afterEach(() => {
  for (const close of closing.splice(0)) close();
});

function opened(routes: Record<string, Handler> = {}) {
  const requests = fakeBackend({
    [`GET ${PATH}/transcript`]: transcriptRoute(FIRST),
    [`GET ${PATH}/verdicts`]: { status: 200, body: [] },
    ...routes,
  });
  const feed = createMeetingFeed(ID, { report: vi.fn(), onRefused: vi.fn() });
  closing.push(feed.open());
  return { feed, requests };
}

describe("createMeetingFeed", () => {
  it("reads what was stored once subscribed, and says every list may have changed", async () => {
    const { feed, requests } = opened();
    await live.connected();
    expect(requests).toHaveLength(0);
    expect(feed.state().connected).toBe(false);

    await live.subscribed();

    await waitFor(() => expect(feed.state().loaded).toBe(true));
    expect(feed.state()).toMatchObject({
      connected: true,
      utterances: [FIRST],
      changes: { materials: 1, artifacts: 1, chat: 1 },
    });
  });

  it("changes only the part a message is about", async () => {
    const { feed } = opened();
    const socket = await live.subscribed();
    await waitFor(() => expect(feed.state().verdictsLoaded && feed.state().loaded).toBe(true));
    const before = feed.state();

    socket.serverSends({ type: "voice", state: "speaking" });
    socket.serverSends({ type: "chat_changed" });

    const after = feed.state();
    expect(after.voice).toBe("speaking");
    expect(after.changes).toEqual({ ...before.changes, chat: before.changes.chat + 1 });
    expect(after.utterances).toBe(before.utterances);
    expect(after.verdicts).toBe(before.verdicts);
    expect(after.artifacts).toBe(before.artifacts);
  });

  it("reads the Verdicts again when a Material changes, keeping one pushed meanwhile", async () => {
    let release = () => {};
    let reads = 0;
    const { feed } = opened({
      [`GET ${PATH}/verdicts`]: () => {
        const none = { status: 200, body: [] };
        if (++reads === 1) return none;
        return new Promise((resolve) => (release = () => resolve(none)));
      },
    });
    const socket = await live.subscribed();
    await waitFor(() => expect(feed.state().verdictsLoaded).toBe(true));

    socket.serverSends({ type: "materials_changed" });
    await waitFor(() => expect(reads).toBe(2));
    socket.serverSends({ type: "verdict", verdict: CORRECTION });
    release();
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(feed.state().verdicts.map((verdict) => verdict.id)).toEqual([CORRECTION.id]);
  });

  it("keeps a voice state pushed while a mute was being answered", async () => {
    let release = () => {};
    const { feed } = opened({
      [`POST ${PATH}/voice/mute`]: () =>
        new Promise((resolve) => {
          release = () => resolve({ status: 200, body: { state: "muted", muted: true } });
        }),
    });
    const socket = await live.subscribed();
    socket.serverSends({ type: "voice", state: "speaking" });

    const muting = feed.muteVoice(true);
    socket.serverSends({ type: "voice", state: "idle" });
    await new Promise((resolve) => setTimeout(resolve, 20));
    release();
    await muting;

    expect(feed.state().voice).toBe("idle");
  });

  it("refreshes for its own change only while nothing would tell it", async () => {
    const { feed } = opened();
    feed.sourcesChanged();
    expect(feed.state().changes.materials).toBe(1);

    await live.subscribed();
    const before = feed.state().changes.materials;
    feed.sourcesChanged();
    expect(feed.state().changes.materials).toBe(before);
  });
});
