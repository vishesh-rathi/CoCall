"use client";

import type { useSignIn, useSignUp } from "@clerk/nextjs";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { authErrorMessage, safeRedirect, withRedirect } from "@/lib/auth";

type Auth = ReturnType<typeof useSignIn>["signIn"] | ReturnType<typeof useSignUp>["signUp"];

/**
 * Signing in or up with Google, which leaves the page: `busy` until it does. `onFailure` hears
 * why it couldn't, and null as each try starts.
 */
export function useGoogleAuth(auth: Auth, onFailure: (why: string | null) => void) {
  const searchParams = useSearchParams();
  const [busy, setBusy] = useState(false);

  async function start() {
    onFailure(null);
    setBusy(true);
    const { error } = await auth.sso({
      strategy: "oauth_google",
      redirectUrl: safeRedirect(searchParams.get("redirect_url")),
      redirectCallbackUrl: withRedirect("/sso-callback", searchParams),
    });
    if (error) {
      setBusy(false);
      onFailure(authErrorMessage(error));
    }
  }

  return { busy, start };
}
