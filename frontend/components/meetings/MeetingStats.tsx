import type { LucideIcon } from "lucide-react";
import { CalendarRangeIcon, RadioIcon, TimerIcon } from "lucide-react";

import type { Meeting } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { CSSProperties } from "react";

const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

/** Three numbers at a glance: what's live, how busy the week was, how much was transcribed. */
export function MeetingStats({ meetings, now = new Date() }: { meetings: Meeting[]; now?: Date }) {
  const live = meetings.filter((m) => m.status === "in_call").length;
  const thisWeek = meetings.filter(
    (m) => now.getTime() - Date.parse(m.created_at) < WEEK_MS,
  ).length;
  const minutes = Math.round(
    meetings.reduce((sum, m) => {
      if (!m.started_at) return sum;
      const end = m.ended_at
        ? Date.parse(m.ended_at)
        : m.status === "in_call"
          ? now.getTime()
          : null;
      return end === null ? sum : sum + Math.max(0, end - Date.parse(m.started_at)) / 60_000;
    }, 0),
  );
  const hours = Math.floor(minutes / 60);

  return (
    <dl className="grid grid-cols-3 gap-2 sm:gap-4">
      <Stat icon={RadioIcon} hue={150} label="Live now" value={String(live)} pulse={live > 0} />
      <Stat icon={CalendarRangeIcon} hue={245} label="This week" value={String(thisWeek)} />
      <Stat
        icon={TimerIcon}
        hue={45}
        label="Transcribed"
        value={hours ? `${hours}h ${minutes % 60}m` : `${minutes}m`}
      />
    </dl>
  );
}

function Stat({
  icon: Icon,
  hue,
  label,
  value,
  pulse = false,
}: {
  icon: LucideIcon;
  hue: number;
  label: string;
  value: string;
  pulse?: boolean;
}) {
  return (
    <div
      style={{ "--hue": hue } as CSSProperties}
      className="surface lift flex min-w-0 flex-col gap-2.5 rounded-2xl p-3 sm:p-5"
    >
      <dt className="flex flex-col items-start gap-2 text-xs font-medium text-muted-foreground sm:flex-row sm:items-center sm:text-sm">
        <span
          className={cn(
            "chip flex size-6 shrink-0 items-center justify-center rounded-lg sm:size-7",
            pulse && "animate-blink",
          )}
          aria-hidden="true"
        >
          <Icon className="size-3.5 sm:size-4" />
        </span>
        {label}
      </dt>
      <dd className="tabular font-display text-xl font-semibold tracking-[-0.03em] sm:text-[1.875rem]">
        {value}
      </dd>
    </div>
  );
}
