"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useApiErrors } from "@/hooks/useApiErrors";
import { listMeetings, type Meeting } from "@/lib/api";
import { keepReading, type Reading } from "@/lib/reading";

/**
 * Every meeting of yours, null until listed, re-read every `intervalMs`, as statuses change on the
 * backend. Only the newest read lands. `error` is why the latest read failed.
 */
export function useMeetings(intervalMs: number) {
  const [meetings, setMeetings] = useState<Meeting[] | null>(null);
  const { error, reportRead } = useApiErrors();
  const reading = useRef<Reading | null>(null);

  /** Settles once it was tried. */
  const refresh = useCallback((): Promise<void> => {
    reading.current?.stop();
    reading.current = keepReading({
      source: "meetings",
      read: listMeetings,
      onRead: setMeetings,
      report: reportRead,
    });
    return reading.current.tried;
  }, [reportRead]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => {
      // One still under way is waited for, so slow answers don't pile up.
      if (reading.current?.state() !== "reading") void refresh();
    }, intervalMs);
    return () => {
      clearInterval(timer);
      reading.current?.stop();
    };
  }, [refresh, intervalMs]);

  return { meetings, error, refresh };
}
