"use client";

import type { SetActiveNavigate } from "@clerk/nextjs/types";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback } from "react";

import { safeRedirect } from "@/lib/auth";

/**
 * Where a finished sign-in or sign-up goes: back to the page that sent the person to sign in,
 * or the meetings. Clerk may decorate the URL (Safari's cookie rules), turning it absolute.
 */
export function useFinishAuth(): SetActiveNavigate {
  const router = useRouter();
  const searchParams = useSearchParams();
  const destination = safeRedirect(searchParams.get("redirect_url"));

  return useCallback<SetActiveNavigate>(
    ({ session, decorateUrl }) => {
      // The only session task CoCall can meet is a required password reset.
      const target = session.currentTask ? "/forgot-password" : destination;
      const url = decorateUrl(target);
      if (url.startsWith("http")) window.location.href = url;
      else router.push(url);
    },
    [destination, router],
  );
}
