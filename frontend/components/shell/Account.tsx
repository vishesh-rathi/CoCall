"use client";

import { UserProfile } from "@clerk/nextjs";

import { AppShell } from "@/components/shell/AppShell";
import { BackLink } from "@/components/shell/BackLink";
import { PageHeader } from "@/components/shell/PageHeader";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * The account dashboard: Clerk's profile screens (name and photo, email addresses, password,
 * connected Google account, signed-in devices, deleting the account) inside CoCall's shell.
 */
export function Account() {
  return (
    <AppShell>
      <main className="mx-auto w-full max-w-5xl flex-1 space-y-6 px-4 pt-5 pb-20 sm:px-6 sm:pt-7">
        <BackLink href="/">All meetings</BackLink>
        <PageHeader
          title="Your account"
          description="Your profile, sign-in methods and the devices you're signed in on."
        />
        <div className="animate-rise">
          <UserProfile path="/account" routing="path" fallback={<ProfileSkeleton />} />
        </div>
      </main>
    </AppShell>
  );
}

function ProfileSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading your account"
      className="surface grid min-h-[34rem] grid-cols-1 overflow-hidden rounded-2xl md:grid-cols-[15rem_1fr]"
    >
      <div className="hidden space-y-3 border-r bg-faint p-6 md:block">
        <Skeleton className="h-5 w-24" />
        <Skeleton className="h-8 w-full" />
        <Skeleton className="h-8 w-full" />
      </div>
      <div className="space-y-6 p-6 sm:p-8">
        <Skeleton className="h-6 w-40" />
        <div className="flex items-center gap-4">
          <Skeleton className="size-12 rounded-full" />
          <Skeleton className="h-4 w-48" />
        </div>
        <Skeleton className="h-4 w-full max-w-md" />
        <Skeleton className="h-4 w-full max-w-sm" />
      </div>
    </div>
  );
}
