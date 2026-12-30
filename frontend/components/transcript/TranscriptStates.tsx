import { Skeleton } from "@/components/ui/skeleton";
import type { MeetingStatus } from "@/lib/api";
import { isActive, TIME_ZONE_LABEL } from "@/lib/meeting";
import { cn } from "@/lib/utils";

/** Where a day's lines begin: the IST day, once, rather than a date on every line. */
export function DayDivider({ day }: { day: string }) {
  return (
    <div
      role="separator"
      aria-label={day}
      className="flex items-center gap-3 pt-6 pb-2 text-xs font-medium text-muted-foreground"
    >
      <span className="h-px flex-1 bg-border/70" aria-hidden="true" />
      <span className="tabular">
        {day}
        <span className="ml-1.5 text-muted-foreground">{TIME_ZONE_LABEL}</span>
      </span>
      <span className="h-px flex-1 bg-border/70" aria-hidden="true" />
    </div>
  );
}

/** What a meeting in progress shows below the last line: CoCall is still listening. */
export function ListeningTail() {
  return (
    <div className="mt-3 flex items-center gap-3 pl-1 text-[0.8125rem] font-medium text-muted-foreground sm:pl-[2.875rem]">
      <Waveform active />
      Listening…
    </div>
  );
}

function Waveform({ active }: { active: boolean }) {
  return (
    <span className="flex h-4 items-center gap-[3px]" aria-hidden="true">
      {[0.55, 1, 0.7, 0.9, 0.5].map((height, index) => (
        <span
          key={index}
          style={{ height: `${height * 100}%`, animationDelay: `${index * 120}ms` }}
          className={cn(
            "w-[3px] origin-center rounded-full bg-brand",
            active ? "animate-wave" : "opacity-40",
          )}
        />
      ))}
    </span>
  );
}

/** Why there are no lines: none can be yet, none was heard, or there never will be any. */
function emptyState(status: MeetingStatus | null, hearing: boolean) {
  switch (status) {
    case "created":
    case "joining":
      return {
        title: "CoCall is joining the call",
        text: "Admit CoCall when it asks to join. Everything said then appears here as it's spoken.",
      };
    case "in_call":
      return hearing
        ? { title: "Listening", text: "Each sentence appears here a moment after it's spoken." }
        : { title: "No audio yet", text: "CoCall is in the call but can't hear anyone." };
    case "failed":
      return { title: "No Transcript", text: "CoCall wasn't able to transcribe this call." };
    default:
      return {
        title: "Nothing was said",
        text: "CoCall didn't hear anyone speak while it was in this call.",
      };
  }
}

export function TranscriptEmpty({
  status,
  hearing,
}: {
  status: MeetingStatus | null;
  hearing: boolean;
}) {
  const { title, text } = emptyState(status, hearing);
  return (
    <div className="flex flex-1 animate-rise flex-col items-center justify-center px-6 py-20 text-center sm:py-24">
      <div className="relative mb-6 grid size-16 place-items-center">
        <span
          aria-hidden="true"
          className="absolute inset-0 rounded-[1.25rem] bg-brand-soft/50 blur-xl dark:bg-brand/15"
        />
        <span className="relative grid size-14 place-items-center rounded-2xl bg-card text-brand-ink shadow-[var(--shadow-raised)]">
          <Waveform active={status !== null && isActive(status) && hearing} />
        </span>
      </div>
      <h3 className="font-display text-xl font-semibold tracking-[-0.02em]">{title}</h3>
      <p className="mt-2 max-w-sm text-[0.9375rem] leading-relaxed text-balance text-muted-foreground">
        {text}
      </p>
    </div>
  );
}

export function LoadingTurns() {
  return (
    <div role="status" aria-label="Loading the Transcript" className="space-y-7 px-4 py-7 sm:px-6">
      {[0.92, 0.7, 0.84].map((width, turn) => (
        <div key={turn} className="grid grid-cols-[2rem_1fr] gap-x-3.5">
          <Skeleton className="size-8 rounded-full" />
          <div className="space-y-3 pt-1.5">
            <Skeleton className="h-4 w-36" />
            <div className="grid grid-cols-[5.5rem_1fr] gap-x-3 gap-y-3">
              <Skeleton className="h-3.5 w-16" />
              <Skeleton className="h-4" style={{ width: `${width * 100}%` }} />
              <Skeleton className="h-3.5 w-16" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
