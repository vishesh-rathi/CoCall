import { ChevronRightIcon, Settings2Icon, VideoIcon } from "lucide-react";
import Link from "next/link";

import { PlatformMark } from "@/components/common/PlatformMark";
import { StatusBadge } from "@/components/common/StatusBadge";
import { EmptyState } from "@/components/common/EmptyState";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Meeting } from "@/lib/api";
import { formatDuration, groupByDay, PLATFORM_LABELS, TIME_ZONE_LABEL } from "@/lib/meeting";
import { formatIstMinute } from "@/lib/time";
import { cn } from "@/lib/utils";

export function MeetingList({ meetings }: { meetings: Meeting[] | null }) {
  if (meetings === null) return <LoadingRows />;
  if (meetings.length === 0) {
    return (
      <EmptyState
        icon={VideoIcon}
        title="No meetings yet"
        size="lg"
        tone="brand"
        className="dot-grid rounded-2xl border border-dashed"
      >
        Paste a meeting link above. CoCall joins, follows every speaker live, and keeps the
        Transcript, answers and Corrections here.
      </EmptyState>
    );
  }
  // Shows the last few meetings and scrolls the rest inside, so the page below never runs on; as
  // tall as the window allows within bounds. The side gutter keeps a raised row's shadow unclipped.
  // Each day's heading stays at the top while its meetings scroll under it.
  // On a phone, scrolling past the list's end carries on down the page instead of stopping.
  // The outer box takes the page's entrance animation, leaving the inner one free for its fade.
  return (
    <div>
      <div
        aria-label="Meetings list"
        role="region"
        tabIndex={0}
        className="scrollbar-slim scroll-fade-bottom -mx-3 max-h-[clamp(20rem,calc(100dvh-14rem),40rem)] space-y-6 overflow-y-auto rounded-xl px-3 pb-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/40 sm:overscroll-contain"
      >
        {groupByDay(meetings).map(([day, group]) => (
          <section key={day} aria-label={day} className="space-y-1">
            <h2 className="sticky top-0 z-20 flex items-center gap-3 bg-background px-1 py-2.5 text-xs font-semibold tracking-[0.06em] text-muted-foreground uppercase">
              {day}
              <span className="h-px flex-1 bg-border" aria-hidden="true" />
              <span className="tabular text-xs font-medium tracking-normal text-muted-foreground normal-case">
                {group.length} {group.length === 1 ? "meeting" : "meetings"}
              </span>
            </h2>
            <ul className="stagger space-y-2">
              {group.map((meeting) => (
                <MeetingRow key={meeting.id} meeting={meeting} />
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}

function MeetingRow({ meeting }: { meeting: Meeting }) {
  const { started_at: started, ended_at: ended } = meeting;
  const live = meeting.status === "in_call";
  // One grid, so each piece is rendered once and only moves: on a phone the badge rides on the
  // title line and the date gets a line of its own; wider, the row reads left to right.
  return (
    <li
      className={cn(
        "group surface lift relative grid items-center gap-x-2.5 rounded-xl px-4 py-3.5 sm:px-5",
        "grid-cols-[minmax(0,auto)_minmax(0,1fr)_auto_auto] [grid-template-areas:'title_badge_set_chev'_'date_date_set_chev'_'url_url_set_chev']",
        "sm:grid-cols-[auto_auto_minmax(0,1fr)_auto_auto_auto] sm:[grid-template-areas:'mark_title_date_badge_set_chev'_'mark_url_url_badge_set_chev']",
        live && "bg-[color-mix(in_oklch,var(--card),var(--success)_6%)]",
      )}
    >
      {live && (
        <span
          className="absolute inset-y-3 left-0 w-1 animate-blink rounded-r-full bg-success"
          aria-hidden="true"
        />
      )}
      <PlatformMark platform={meeting.platform} className="mr-1.5 [grid-area:mark] max-sm:hidden" />
      <Link
        href={`/meetings/${meeting.id}`}
        className="truncate font-display text-base font-semibold tracking-[-0.015em] outline-none [grid-area:title] after:absolute after:inset-0 after:rounded-[inherit] focus-visible:after:ring-3 focus-visible:after:ring-ring/40 focus-visible:after:ring-inset sm:self-baseline"
        aria-label={`${PLATFORM_LABELS[meeting.platform]} meeting, ${formatIstMinute(meeting.created_at)} ${TIME_ZONE_LABEL}`}
      >
        {PLATFORM_LABELS[meeting.platform]}
      </Link>
      <time
        dateTime={meeting.created_at}
        className="tabular mt-0.5 min-w-0 text-[0.8125rem] font-medium text-muted-foreground [grid-area:date] sm:mt-0 sm:self-baseline sm:truncate"
      >
        <span className="whitespace-nowrap">
          {formatIstMinute(meeting.created_at)} {TIME_ZONE_LABEL}
        </span>
        {started && ended && (
          <span className="whitespace-nowrap"> · {formatDuration(started, ended)}</span>
        )}
      </time>
      <div className="mt-1 min-w-0 space-y-1 text-[0.8125rem] [grid-area:url]">
        <p className="truncate font-mono text-muted-foreground">{meeting.url}</p>
        {meeting.status === "failed" && meeting.failure_reason && (
          <p className="text-pretty text-foreground/85">{meeting.failure_reason}</p>
        )}
      </div>
      <span className="justify-self-start [grid-area:badge] sm:ml-1.5">
        <StatusBadge status={meeting.status} />
      </span>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            asChild
            variant="ghost"
            size="icon-sm"
            className="relative z-10 text-muted-foreground [grid-area:set] [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:group-hover:opacity-100 [@media(hover:hover)]:focus-visible:opacity-100"
          >
            <Link href={`/meetings/${meeting.id}/settings`} aria-label="Settings">
              <Settings2Icon />
            </Link>
          </Button>
        </TooltipTrigger>
        <TooltipContent>Settings</TooltipContent>
      </Tooltip>
      <ChevronRightIcon
        className="size-4 shrink-0 text-muted-foreground/80 transition-all duration-200 [grid-area:chev] group-hover:translate-x-1 group-hover:text-brand-ink"
        aria-hidden="true"
      />
    </li>
  );
}

function LoadingRows() {
  return (
    <div role="status" aria-label="Loading meetings" className="surface divide-y rounded-2xl">
      {[0, 1, 2].map((row) => (
        <div key={row} className="flex items-center gap-4 px-5 py-4">
          <Skeleton className="size-10 rounded-[0.625rem]" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-4 w-40" />
            <Skeleton className="h-3 w-64 max-w-full" />
          </div>
          <Skeleton className="h-6 w-16 rounded-full" />
        </div>
      ))}
    </div>
  );
}
