"use client";

import { PlusIcon } from "lucide-react";
import Link from "next/link";

import { PlatformLogo } from "@/components/common/PlatformMark";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Meeting } from "@/lib/api";
import { formatDuration, groupByDay, PLATFORM_LABELS } from "@/lib/meeting";
import { formatIstMinute } from "@/lib/time";
import { cn } from "@/lib/utils";
import { useMeetings } from "@/hooks/useMeetings";

const REFRESH_INTERVAL_MS = 10_000;

/**
 * Every meeting of yours, by day, beside the one open: one click to another, and a live one
 * shows it's live.
 */
export function MeetingsRail({ currentId, className }: { currentId: string; className?: string }) {
  // The page itself still works if this fails; the list says it couldn't load.
  const { meetings, error } = useMeetings(REFRESH_INTERVAL_MS);

  return (
    <nav
      aria-label="Your meetings"
      className={cn(
        "sticky top-[calc(3.5rem+1px)] h-[calc(100dvh-3.5rem-1px)] w-[17rem] shrink-0 flex-col border-r bg-faint/60",
        className,
      )}
    >
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 pr-3 pl-5">
        <Link
          href="/"
          className="text-[0.8125rem] font-semibold tracking-wide text-muted-foreground uppercase transition-colors hover:text-foreground"
        >
          Meetings
        </Link>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              asChild
              variant="ghost"
              size="icon-sm"
              className="text-muted-foreground hover:text-foreground"
            >
              <Link href="/" aria-label="Send CoCall to a call">
                <PlusIcon />
              </Link>
            </Button>
          </TooltipTrigger>
          <TooltipContent>Send CoCall to a call</TooltipContent>
        </Tooltip>
      </div>
      <div className="scrollbar-slim min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 pb-6">
        {meetings === null ? (
          error ? (
            <p className="px-2 text-sm text-muted-foreground">Couldn&apos;t load your meetings.</p>
          ) : (
            <RailSkeleton />
          )
        ) : (
          <div className="space-y-5">
            {groupByDay(meetings).map(([day, group]) => (
              <section key={day} aria-label={day}>
                <h3 className="px-2 pb-1.5 text-xs font-medium text-muted-foreground">{day}</h3>
                <ul className="space-y-0.5">
                  {group.map((meeting) => (
                    <li key={meeting.id}>
                      <RailItem meeting={meeting} current={meeting.id === currentId} />
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </div>
    </nav>
  );
}

function RailItem({ meeting, current }: { meeting: Meeting; current: boolean }) {
  const live = meeting.status === "in_call";
  return (
    <Link
      href={`/meetings/${meeting.id}`}
      aria-current={current ? "page" : undefined}
      className={cn(
        "group/item relative flex items-center gap-3 rounded-lg px-2 py-2 transition-colors duration-150 outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
        current
          ? "bg-card shadow-[var(--shadow-card)] dark:bg-white/[0.06]"
          : "hover:bg-foreground/[0.04]",
      )}
    >
      {current && (
        <span
          aria-hidden="true"
          className="absolute inset-y-2 -left-3 w-[3px] animate-in rounded-r-full bg-brand fade-in"
        />
      )}
      <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-card shadow-[inset_0_0_0_1px_var(--border)] dark:bg-white/[0.05]">
        <PlatformLogo platform={meeting.platform} className="size-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span
          className={cn(
            "block truncate text-sm leading-snug",
            current ? "font-semibold text-foreground" : "font-medium text-foreground/85",
          )}
        >
          {PLATFORM_LABELS[meeting.platform]}
        </span>
        <RailWhen meeting={meeting} />
      </span>
      {live && (
        <span className="flex shrink-0 items-center gap-1 text-[0.6875rem] font-semibold tracking-wide text-[oklch(0.5_0.13_150)] uppercase dark:text-live">
          <span className="size-1.5 animate-blink rounded-full bg-live" aria-hidden="true" />
          Live
        </span>
      )}
    </Link>
  );
}

/** When it was, how long it ran, and why there's nothing if CoCall couldn't join. */
function RailWhen({ meeting }: { meeting: Meeting }) {
  const { started_at: started, ended_at: ended } = meeting;
  const failed = meeting.status === "failed";
  return (
    <span
      className="tabular block truncate text-xs text-muted-foreground"
      title={(failed && meeting.failure_reason) || undefined}
    >
      {formatIstMinute(meeting.created_at)}
      {started && ended && ` · ${formatDuration(started, ended)}`}
      {failed && " · Couldn't join"}
    </span>
  );
}

function RailSkeleton() {
  return (
    <div role="status" aria-label="Loading your meetings" className="space-y-3 px-2 pt-1">
      {[0, 1, 2, 3].map((row) => (
        <div key={row} className="flex items-center gap-3">
          <Skeleton className="size-8 rounded-lg" />
          <div className="flex-1 space-y-1.5">
            <Skeleton className="h-3.5 w-24" />
            <Skeleton className="h-3 w-16" />
          </div>
        </div>
      ))}
    </div>
  );
}
