"use client";

import { createContext, useContext, useEffect, useState, useSyncExternalStore } from "react";

import {
  createMeetingFeed,
  type FeedState,
  type MeetingFeed,
  type OpenableFeed,
} from "@/lib/meetingFeed";
import type { ReportRead } from "@/lib/reading";

/** The open meeting's feed, for every card on its page. */
export const MeetingFeedContext = createContext<MeetingFeed | null>(null);

export function useMeetingFeed(): MeetingFeed {
  const feed = useContext(MeetingFeedContext);
  if (feed === null) throw new Error("Only for a component inside a meeting's page");
  return feed;
}

/** One part of what the page's feed knows. Only a change to that part draws the caller again. */
export function useFeed<T>(select: (state: FeedState) => T): T {
  return useFeedPart(useMeetingFeed(), select);
}

/** As `useFeed`, for the page itself. `select` picks a part and never builds a new object. */
export function useFeedPart<T>(feed: MeetingFeed, select: (state: FeedState) => T): T {
  const read = () => select(feed.state());
  return useSyncExternalStore(feed.subscribe, read, read);
}

/** The meeting's feed, open while the page is. `active` is whether the call may still say more. */
export function useOpenMeetingFeed(
  meetingId: string,
  active: boolean,
  report: ReportRead,
  onRefused: (value: true) => void,
): OpenableFeed {
  // One per page: `MeetingDetail` gives each meeting a page of its own.
  const [feed] = useState(() =>
    createMeetingFeed(meetingId, { report, onRefused: () => onRefused(true) }),
  );
  useEffect(() => feed.setActive(active), [feed, active]);
  useEffect(() => feed.open(), [feed]);
  return feed;
}
