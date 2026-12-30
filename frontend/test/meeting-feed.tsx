import { act } from "@testing-library/react";
import type { ReactNode } from "react";
import { vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { MeetingFeedContext } from "@/hooks/useMeetingFeed";
import { createMeetingFeed, type FeedState, type MeetingFeed } from "@/lib/meetingFeed";

/** A feed a test drives by hand, for drawing one card without the meeting's page. */
export function aFeed(initial: Partial<FeedState> = {}) {
  const start = createMeetingFeed("unopened", { report: vi.fn(), onRefused: vi.fn() }).state();
  let state = { ...start, ...initial };
  const listeners = new Set<() => void>();
  const feed: MeetingFeed = {
    state: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    muteVoice: vi.fn(async () => undefined),
    sourcesChanged: vi.fn(),
  };
  function set(changed: Partial<FeedState>) {
    act(() => {
      state = { ...state, ...changed };
      for (const listener of listeners) listener();
    });
  }
  return {
    ...feed,
    set,
    /** Says that list may have changed. */
    outdate: (list: keyof FeedState["changes"]) =>
      set({ changes: { ...state.changes, [list]: state.changes[list] + 1 } }),
  };
}

/** Draws `card` as on the page of the meeting `feed` follows. */
export function onPage(card: ReactNode, feed: MeetingFeed = aFeed()) {
  return (
    <MeetingFeedContext value={feed}>
      <TooltipProvider>{card}</TooltipProvider>
    </MeetingFeedContext>
  );
}
