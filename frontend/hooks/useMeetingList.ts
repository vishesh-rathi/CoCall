"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { keepReading, type Reading, type ReportRead } from "@/lib/reading";

/** A meeting list and its local edits, known to the page as `source`. Only the newest read may
 * land, and a successful edit supersedes a read already in flight. A failed read is tried again
 * until it lands. Each list has its own, so changing a file never cancels a read of the Trash. */
export function useMeetingList<T>(
  meetingId: string,
  source: string,
  list: (id: string) => Promise<T[]>,
  revision: number,
  report: ReportRead,
) {
  const [items, setItems] = useState<T[] | null>(null);
  const reading = useRef<Reading | null>(null);
  const loaded = useRef(false);
  const latestRevision = useRef(revision);

  /** Settles once it was tried; a failure is reported and tried again in the background. */
  const refresh = useCallback((): Promise<void> => {
    reading.current?.stop();
    reading.current = keepReading({
      source,
      read: () => list(meetingId),
      onRead: (latest) => {
        loaded.current = true;
        setItems(latest);
      },
      report,
    });
    return reading.current.tried;
  }, [meetingId, source, list, report]);

  useEffect(() => {
    latestRevision.current = revision;
    void refresh();
    return () => reading.current?.stop();
  }, [refresh, revision]);

  const change = useCallback(
    (update: (current: T[]) => T[]) => {
      // Another Panel may have changed the same file while this edit was returning.
      // Neither the delayed reply nor the intervening read is guaranteed to be current.
      // A list never read has nothing to edit either: the edit alone would pass for all of it.
      if (latestRevision.current !== revision || !loaded.current) {
        void refresh();
        return;
      }
      // A read under way or failing may hold another Panel's change: the edit drops it, so
      // read again.
      const unread = reading.current?.state() !== "read";
      reading.current?.stop();
      setItems((current) => update(current ?? []));
      if (unread) void refresh();
    },
    [revision, refresh],
  );

  return { items, change, refresh };
}
