"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError, getMeeting, type Meeting } from "@/lib/api";
import { isActive } from "@/lib/meeting";
import { isLasting, type ReportRead } from "@/lib/reading";
import { sameJson } from "@/lib/same";

const REFRESH_INTERVAL_MS = 5000;

const accessEnded = (error: unknown) =>
  error instanceof ApiError && (error.status === 403 || error.status === 404);

/**
 * The meeting, re-read while the backend may still change its status. `onChanged` takes the
 * meeting as a change here left it, over any read that began before the change was made.
 */
export function useMeeting(
  meetingId: string,
  report: ReportRead,
  onRefused: (value: true) => void,
) {
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const changes = useRef(0);

  useEffect(() => {
    let stopped = false;
    let reading = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function load() {
      if (stopped || reading) return;
      clearTimeout(timer);
      reading = true;
      const before = changes.current;
      try {
        const latest = await getMeeting(meetingId);
        if (stopped) return;
        report("meeting", null);
        // An equal re-read keeps the same object, so the page isn't drawn again for it.
        if (changes.current === before) {
          setMeeting((known) => (sameJson(known, latest) ? known : latest));
        }
        if (isActive(latest.status)) timer = setTimeout(load, REFRESH_INTERVAL_MS);
      } catch (error) {
        if (stopped) return;
        // Access can end while the socket is offline. Clear the entire meeting
        // even if a transient error was already shown.
        if (accessEnded(error)) {
          onRefused(true);
          return;
        }
        report("meeting", error, () => void load());
        // A passing failure shouldn't freeze the status of a meeting still in progress.
        if (!isLasting(error)) timer = setTimeout(load, REFRESH_INTERVAL_MS);
      } finally {
        reading = false;
      }
    }
    void load();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [meetingId, report, onRefused]);

  function onChanged(changed: Meeting) {
    changes.current += 1;
    setMeeting(changed);
  }

  return { meeting, onChanged };
}
