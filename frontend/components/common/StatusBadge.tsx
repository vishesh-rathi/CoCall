import type { MeetingStatus } from "@/lib/api";
import { STATUS_LABELS } from "@/lib/meeting";
import { cn } from "@/lib/utils";

const PILL =
  "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium whitespace-nowrap";

// Quiet pills told apart by their dot: green while CoCall listens, red only when something failed.
const LIVE =
  "bg-success/12 text-[oklch(0.42_0.1_150)] ring-1 ring-success/25 ring-inset dark:text-[oklch(0.85_0.11_150)]";
const NEUTRAL = "bg-muted text-muted-foreground ring-1 ring-border ring-inset";
const FAILED =
  "bg-destructive/8 text-[oklch(0.48_0.15_27)] ring-1 ring-destructive/20 ring-inset dark:text-[oklch(0.8_0.1_27)]";

const TONE: Record<MeetingStatus, { pill: string; dot: string }> = {
  created: { pill: NEUTRAL, dot: "bg-muted-foreground/60" },
  joining: { pill: NEUTRAL, dot: "bg-warning animate-blink" },
  in_call: { pill: LIVE, dot: "bg-success animate-blink" },
  ended: { pill: NEUTRAL, dot: "bg-muted-foreground/50" },
  failed: { pill: FAILED, dot: "bg-destructive" },
};

/** A meeting's state at a glance: a blinking green dot while CoCall listens. */
export function StatusBadge({ status }: { status: MeetingStatus }) {
  const tone = TONE[status];
  return (
    <span className={cn(PILL, tone.pill)}>
      <span className={cn("size-1.5 rounded-full", tone.dot)} aria-hidden="true" />
      {STATUS_LABELS[status]}
    </span>
  );
}

/** The page lost its live connection and is making another: what's said shows late. */
export function ReconnectingBadge() {
  return (
    <span role="status" className={cn(PILL, NEUTRAL)}>
      <span className="size-1.5 animate-blink rounded-full bg-warning" aria-hidden="true" />
      Reconnecting
    </span>
  );
}

/** A meeting CoCall is listening to right now: a blinking green marker. */
export function LiveBadge() {
  return (
    <span className={cn(PILL, LIVE, "font-semibold tracking-wide uppercase")}>
      <span className="size-1.5 animate-blink rounded-full bg-success" aria-hidden="true" />
      Live
    </span>
  );
}
