import { CalendarIcon } from "lucide-react";
import type { ReactNode } from "react";

import { PlatformMark } from "@/components/common/PlatformMark";
import { StatusBadge } from "@/components/common/StatusBadge";
import { Skeleton } from "@/components/ui/skeleton";
import type { Meeting } from "@/lib/api";
import { formatDuration, PLATFORM_LABELS, TIME_ZONE_LABEL } from "@/lib/meeting";
import { formatIstMinute, formatIstSpan } from "@/lib/time";

/** The meeting page's title: platform, status and when; `children` are its actions. */
export function MeetingHeader({ meeting, children }: { meeting: Meeting; children: ReactNode }) {
  const started = meeting.started_at ?? meeting.created_at;
  const [from, to] = meeting.ended_at
    ? formatIstSpan(started, meeting.ended_at)
    : [formatIstMinute(started)];
  return (
    <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex min-w-0 items-start gap-3.5 sm:items-center sm:gap-4">
        <PlatformMark platform={meeting.platform} size="lg" className="max-sm:size-11" />
        <div className="min-w-0 space-y-1.5">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <h1 className="font-display text-[1.625rem] leading-tight font-semibold tracking-[-0.025em] sm:text-[1.875rem]">
              {PLATFORM_LABELS[meeting.platform]}
            </h1>
            <StatusBadge status={meeting.status} />
          </div>
          {/* One run of text with the icon beside it, so a narrow screen wraps it as a sentence. */}
          <p className="tabular flex items-start gap-1.5 text-sm text-muted-foreground sm:text-[0.9375rem]">
            <CalendarIcon
              className="mt-[0.1875rem] size-3.5 shrink-0 text-brand-ink sm:size-4"
              aria-hidden="true"
            />
            <span className="min-w-0">
              <span className="whitespace-nowrap">{from}</span>
              {to && (
                <>
                  {" – "}
                  <span className="whitespace-nowrap">{to}</span>
                </>
              )}
              {` ${TIME_ZONE_LABEL}`}
              {meeting.started_at && meeting.ended_at && (
                <span className="whitespace-nowrap">
                  {" "}
                  · {formatDuration(meeting.started_at, meeting.ended_at)}
                </span>
              )}
            </span>
          </p>
          {meeting.status === "failed" && meeting.failure_reason && (
            <p className="text-sm text-pretty text-foreground">{meeting.failure_reason}</p>
          )}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-2">{children}</div>
    </div>
  );
}

export function HeaderSkeleton() {
  return (
    <div className="flex items-center gap-4">
      <Skeleton className="size-12 rounded-xl" />
      <div className="space-y-2.5">
        <Skeleton className="h-7 w-64" />
        <Skeleton className="h-4 w-48" />
      </div>
    </div>
  );
}
