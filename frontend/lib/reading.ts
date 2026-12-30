// Reads that recover by themselves: one failed request must never leave the page short of data.

import { ApiError, SignedOutError } from "@/lib/api";

const FIRST_RETRY_MS = 1000;
const LONGEST_RETRY_MS = 30_000;

/**
 * How long to wait before trying again after `failures` failures in a row: doubling from 1 s to
 * 30 s, each a random 50-100% of that, so tabs that lost the backend together don't all come back
 * at the same instant.
 */
export function retryDelay(failures: number): number {
  const longest = Math.min(LONGEST_RETRY_MS, FIRST_RETRY_MS * 2 ** failures);
  return Math.round(longest * (0.5 + Math.random() / 2));
}

/** A failure that reading again won't cure: signed out, or the thing gone or refused. */
export function isLasting(failure: unknown): boolean {
  if (failure instanceof SignedOutError) return true;
  return (
    failure instanceof ApiError &&
    failure.status >= 400 &&
    failure.status < 500 &&
    failure.status !== 408 &&
    failure.status !== 429
  );
}

/** How a source's latest read went: its failure, with how to read it again now, or null. */
export type ReportRead = (source: string, failure: unknown, retry?: () => void) => void;

export type Reading = {
  /** Drops the read: nothing of it lands or is reported any more. */
  stop: () => void;
  state: () => "reading" | "read" | "failing";
  /** Settles once the first attempt has, however it went. */
  tried: Promise<void>;
};

/** Reads `source` until it succeeds, waiting longer after each failure, or until stopped. */
export function keepReading<T>({
  source,
  read,
  onRead,
  report,
}: {
  source: string;
  read: () => Promise<T>;
  onRead: (value: T) => void;
  report: ReportRead;
}): Reading {
  let state: ReturnType<Reading["state"]> = "reading";
  let stopped = false;
  let busy = false;
  let failures = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  async function attempt(): Promise<void> {
    if (stopped || busy) return;
    clearTimeout(timer);
    busy = true;
    const landed = await read().then(
      (value) => () => {
        state = "read";
        report(source, null);
        onRead(value);
      },
      (failure: unknown) => () => {
        state = "failing";
        report(source, failure, () => void attempt());
        if (!isLasting(failure)) timer = setTimeout(attempt, retryDelay(failures++));
      },
    );
    busy = false;
    if (!stopped) landed();
  }

  return {
    tried: attempt(),
    state: () => state,
    stop: () => {
      stopped = true;
      clearTimeout(timer);
    },
  };
}
