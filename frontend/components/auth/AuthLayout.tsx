import { LockIcon } from "lucide-react";
import { type ReactNode, Suspense } from "react";

import { BrandLink } from "@/components/shell/Brand";
import { AgentShowcase } from "@/components/auth/AgentShowcase";

/**
 * Every sign-in and sign-up step: the form on a frosted card at the left, the Agent at work in a
 * call at the right, over one warm, slowly drifting backdrop that follows the theme.
 */
export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="relative isolate min-h-dvh overflow-hidden bg-background">
      <Backdrop />
      <div className="mx-auto grid min-h-dvh max-w-[92rem] lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        <div className="flex min-h-dvh flex-col px-5 py-6 sm:px-10 sm:py-8">
          <header>
            <BrandLink />
          </header>
          <main className="flex flex-1 items-center justify-center py-10">
            <div className="w-full max-w-[26rem] animate-rise rounded-[1.75rem] border border-white/60 bg-card/75 p-7 shadow-[0_1px_2px_oklch(0.35_0.06_50/0.06),0_24px_60px_-24px_oklch(0.35_0.08_45/0.28)] backdrop-blur-2xl sm:p-9 dark:border-white/[0.07] dark:bg-card/70 dark:shadow-[0_24px_60px_-24px_oklch(0_0_0/0.7)]">
              <Suspense>{children}</Suspense>
            </div>
          </main>
          <footer className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-xs text-muted-foreground">
            <span>© {new Date().getFullYear()} CoCall</span>
            <span className="inline-flex items-center gap-1.5">
              <LockIcon className="size-3" aria-hidden="true" />
              Your calls and Materials stay with you and the people you choose.
            </span>
          </footer>
        </div>
        <aside className="hidden items-center py-10 pr-10 pl-4 lg:flex xl:pr-16" aria-hidden="true">
          <AgentShowcase />
        </aside>
      </div>
    </div>
  );
}

/** Soft pools of warm light on a faint dot grid. */
function Backdrop() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10">
      <div className="drift absolute -top-[20%] right-[-10%] size-[60rem] rounded-full bg-[radial-gradient(closest-side,oklch(0.86_0.11_58/0.7),transparent)] dark:bg-[radial-gradient(closest-side,oklch(0.45_0.13_48/0.35),transparent)]" />
      <div className="drift-slow absolute bottom-[-30%] left-[25%] size-[52rem] rounded-full bg-[radial-gradient(closest-side,oklch(0.88_0.08_18/0.55),transparent)] dark:bg-[radial-gradient(closest-side,oklch(0.42_0.12_20/0.25),transparent)]" />
      <div className="drift absolute top-[30%] -left-[15%] size-[40rem] rounded-full bg-[radial-gradient(closest-side,oklch(0.93_0.06_85/0.8),transparent)] dark:bg-[radial-gradient(closest-side,oklch(0.38_0.06_70/0.25),transparent)]" />
      <div className="absolute inset-0 bg-[radial-gradient(oklch(0.4_0.05_50/0.09)_1px,transparent_1px)] [mask-image:radial-gradient(ellipse_at_70%_40%,black,transparent_75%)] [background-size:24px_24px] dark:bg-[radial-gradient(oklch(1_0_0/0.06)_1px,transparent_1px)]" />
    </div>
  );
}
