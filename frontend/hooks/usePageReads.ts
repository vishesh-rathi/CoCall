"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useApiErrors } from "@/hooks/useApiErrors";
import { messageOf, SignedOutError } from "@/lib/api";
import type { ReportRead } from "@/lib/reading";

type Failed = { message: string; retry?: () => void };

/**
 * How a page's reads are going, by source: a source's failure shows until that source reads
 * again. `retry` reads every failing one now, and so does coming back online. Signed out goes to
 * sign-in, whatever found it out.
 */
export function usePageReads() {
  const { handleError } = useApiErrors();
  const [failed, setFailed] = useState<ReadonlyMap<string, Failed>>(new Map());

  const report = useCallback<ReportRead>(
    (source, failure, retry) => {
      if (failure instanceof SignedOutError) {
        handleError(failure);
        return;
      }
      const message = failure === null ? null : messageOf(failure);
      setFailed((current) => {
        if (message === null && !current.has(source)) return current;
        const next = new Map(current);
        if (message === null) next.delete(source);
        else next.set(source, { message, retry });
        return next;
      });
    },
    [handleError],
  );

  const latest = useRef(failed);
  useEffect(() => {
    latest.current = failed;
  });
  const retry = useCallback(() => {
    for (const { retry: again } of latest.current.values()) again?.();
  }, []);
  useEffect(() => {
    window.addEventListener("online", retry);
    return () => window.removeEventListener("online", retry);
  }, [retry]);

  const [first] = failed.values();
  return { error: first?.message ?? null, report, retry };
}
