import { CircleAlertIcon, CircleCheckIcon, ScaleIcon } from "lucide-react";
import { type PointerEvent, useEffect, useRef, useState } from "react";

import { CitationItem } from "@/components/verdicts/Citation";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { Verdict } from "@/lib/api";
import { cn } from "@/lib/utils";

/** How long the pointer may be off the ✓ and its card before the card closes. */
const HOVER_CLOSE_MS = 150;

/**
 * A ✓ after a line whose Claims the Sources bear out. Hovering it shows the Claims and their
 * quotes, for as long as the pointer is on the ✓ or the card (so its links can be clicked). A
 * click, tap or Enter opens it to stay, until a click elsewhere or Escape.
 */
export function SupportedMark({ meetingId, verdicts }: { meetingId: string; verdicts: Verdict[] }) {
  const [open, setOpen] = useState(false);
  const closing = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Opened by hovering: focus stays where it was. Opened by click or keyboard: it moves in.
  const byHover = useRef(false);

  const stay = () => {
    if (closing.current) clearTimeout(closing.current);
    closing.current = null;
  };
  const hoverIn = (event: PointerEvent) => {
    if (event.pointerType !== "mouse") return;
    stay();
    if (!open) {
      byHover.current = true;
      setOpen(true);
    }
  };
  const hoverOut = (event: PointerEvent) => {
    if (event.pointerType !== "mouse" || !byHover.current) return;
    stay();
    closing.current = setTimeout(() => setOpen(false), HOVER_CLOSE_MS);
  };
  useEffect(() => stay, []);

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        stay();
        byHover.current = false;
        setOpen(next);
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label="Supported by a Source"
          onPointerEnter={hoverIn}
          onPointerLeave={hoverOut}
          onClick={(event) => {
            // Clicking a card hovering open keeps it open, rather than closing it.
            if (open && byHover.current) {
              event.preventDefault();
              byHover.current = false;
            }
          }}
          className="ml-1.5 inline-flex size-5 translate-y-[0.2rem] items-center justify-center rounded-full text-[oklch(0.5_0.13_150)] outline-none focus-visible:ring-2 focus-visible:ring-ring/60 dark:text-success"
        >
          <CircleCheckIcon className="size-4" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        side="top"
        className="w-80 gap-3 p-3"
        onPointerEnter={hoverIn}
        onPointerLeave={hoverOut}
        onOpenAutoFocus={(event) => byHover.current && event.preventDefault()}
      >
        {verdicts.map((verdict) => (
          <div key={verdict.id} className="space-y-1.5">
            <p className="text-sm font-medium">Supported: {verdict.claim}</p>
            <Citations meetingId={meetingId} verdict={verdict} />
          </div>
        ))}
      </PopoverContent>
    </Popover>
  );
}

/** A Correction under the line it corrects: what the Sources say, and where, on request. */
export function CorrectionNote({ meetingId, verdict }: { meetingId: string; verdict: Verdict }) {
  return (
    <div
      role="note"
      aria-label="Correction"
      className="mt-2 max-w-[72ch] rounded-lg border border-warning/35 bg-warning/[0.08] px-3 py-2 text-sm"
    >
      <p className="flex items-start gap-2">
        <CircleAlertIcon
          className="mt-0.5 size-4 shrink-0 text-[oklch(0.5_0.13_62)] dark:text-warning"
          aria-hidden="true"
        />
        <span>
          <span className="font-semibold">Correction: </span>
          {verdict.correction}
        </span>
      </p>
      <Citations meetingId={meetingId} verdict={verdict} className="mt-1.5 pl-6" />
    </div>
  );
}

/**
 * Conflicting Sources under the line: a Material and a Trusted Source disagree, so both Citations
 * show side by side and neither is taken as a Correction or a ✓.
 */
export function ConflictNote({ meetingId, verdict }: { meetingId: string; verdict: Verdict }) {
  return (
    <div
      role="note"
      aria-label="Conflicting Sources"
      className="mt-2 max-w-[72ch] space-y-2.5 rounded-lg border bg-muted/50 px-3 py-2 text-sm"
    >
      <p className="flex items-start gap-2">
        <ScaleIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <span>
          <span className="font-semibold">Conflicting Sources: </span>
          {verdict.claim}
        </span>
      </p>
      <div className="grid gap-3 pl-6 sm:grid-cols-2">
        {verdict.findings.map((finding) => (
          <div key={finding.source} className="min-w-0 space-y-1">
            <p className="text-xs font-semibold text-foreground/80">
              {finding.source === "materials" ? "The Material" : "A Trusted Source"}{" "}
              {finding.outcome === "supported" ? "supports it" : "contradicts it"}
            </p>
            {finding.citation && (
              <CitationItem meetingId={meetingId} citation={finding.citation} open />
            )}
          </div>
        ))}
      </div>
      <p className="pl-6 text-xs text-muted-foreground">
        The Material and a Trusted Source disagree, so check before relying on either.
      </p>
    </div>
  );
}

function Citations({
  meetingId,
  verdict,
  className,
}: {
  meetingId: string;
  verdict: Verdict;
  className?: string;
}) {
  const citations = verdict.findings.flatMap((finding) => finding.citation ?? []);
  if (citations.length === 0) return null;
  return (
    <ul aria-label="Citations" className={cn("space-y-1", className)}>
      {citations.map((citation, index) => (
        <li key={index}>
          <CitationItem meetingId={meetingId} citation={citation} />
        </li>
      ))}
    </ul>
  );
}
