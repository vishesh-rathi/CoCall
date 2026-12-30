"use client";

import { HandleSSOCallback } from "@clerk/nextjs";
import { useRouter, useSearchParams } from "next/navigation";

import { BrandMark } from "@/components/shell/Brand";
import { Spinner } from "@/components/ui/spinner";
import { useFinishAuth } from "@/hooks/useFinishAuth";
import { withRedirect } from "@/lib/auth";

/** Where Google sends people back: Clerk finishes the sign-in or sign-up, then we move on. */
export function SsoCallback() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const finish = useFinishAuth();
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-5 bg-background px-6 text-center">
      <BrandMark className="size-10 animate-pulse" />
      <div className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
        <Spinner />
        Signing you in with Google…
      </div>
      <HandleSSOCallback
        navigateToApp={finish}
        navigateToSignIn={() => router.replace(withRedirect("/sign-in", searchParams))}
        navigateToSignUp={() => router.replace(withRedirect("/sign-up/continue", searchParams))}
      />
    </main>
  );
}
