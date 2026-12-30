"use client";

import { useCallback, useEffect, useState } from "react";

import { useApiErrors } from "@/hooks/useApiErrors";
import { listMeetings, type Meeting } from "@/lib/api";

/**
 * Every meeting of yours, null until listed, re-read every `intervalMs`, as statuses change on the
 * backend. `error` is why the latest read failed.
 */
export function useMeetings(intervalMs: number) {
  const [meetings, setMeetings] = useState<Meeting[] | null>(null);
  const { error, setError, handleError } = useApiErrors();

  const refresh = useCallback(async () => {
    try {
      setMeetings(await listMeetings());
      setError(null);
    } catch (failure) {
      handleError(failure);
    }
  }, [handleError, setError]);

  useEffect(() => {
    const initial = setTimeout(refresh, 0);
    const timer = setInterval(refresh, intervalMs);
    return () => {
      clearTimeout(initial);
      clearInterval(timer);
    };
  }, [refresh, intervalMs]);

  return { meetings, error, refresh };
}
