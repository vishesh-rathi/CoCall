"use client";

import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import { messageOf, SignedOutError } from "@/lib/api";
import type { ReportRead } from "@/lib/reading";

/**
 * Sign-in, then back to this page, as the proxy does for a page opened signed out (the home page
 * is where sign-in lands anyway). `safeRedirect` checks the address again on the way back.
 */
function signInAndComeBack(): string {
  const here = `${window.location.pathname}${window.location.search}`;
  return here === "/" ? "/sign-in" : `/sign-in?redirect_url=${encodeURIComponent(here)}`;
}

/**
 * A page's or card's API failures: signed out goes to sign-in, anything else becomes `error`, to
 * show next to what was tried.
 */
export function useApiErrors() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const handleError = useCallback(
    (failure: unknown) => {
      if (failure instanceof SignedOutError) router.replace(signInAndComeBack());
      else setError(messageOf(failure));
    },
    [router],
  );

  /** For a `keepReading` whose failure shows here, and goes once it reads. */
  const reportRead = useCallback<ReportRead>(
    (_source, failure) => (failure === null ? setError(null) : handleError(failure)),
    [handleError],
  );

  /** Makes a change, in place of the last one's error; whether it was made. */
  async function attempt(change: () => Promise<void>): Promise<boolean> {
    setError(null);
    try {
      await change();
      return true;
    } catch (failure) {
      handleError(failure);
      return false;
    }
  }

  return { error, setError, handleError, reportRead, attempt };
}
