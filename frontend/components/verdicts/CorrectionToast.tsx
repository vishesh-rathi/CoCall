"use client";

import { ArrowRightIcon, TriangleAlertIcon, XIcon } from "lucide-react";

import { Button } from "@/components/ui/button";

type Props = {
  /** "Correction", or a summary like "7 Corrections you haven't seen". */
  title: string;
  /** What the Materials say instead. */
  correction: string | null;
  /** Who said what, when it's one Correction. */
  said?: { speaker: string | undefined; claim: string };
  showLabel: string;
  onShow: () => void;
  onDismiss: () => void;
};

/**
 * An alert that a Claim contradicts the Materials: amber, so it reads as a warning at a glance in
 * the middle of a call, and it stays until opened or dismissed.
 */
export function CorrectionToast({ title, correction, said, showLabel, onShow, onDismiss }: Props) {
  return (
    <div
      role="group"
      aria-label="Correction"
      className="relative flex w-[26rem] max-w-[calc(100vw-2rem)] gap-3 overflow-hidden rounded-xl border border-warning/45 bg-popover py-3.5 pr-3 pl-4 text-popover-foreground shadow-float"
    >
      <span aria-hidden="true" className="absolute inset-y-0 left-0 w-1 bg-warning" />
      <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg bg-warning/15 text-[oklch(0.5_0.13_62)] dark:text-warning">
        <TriangleAlertIcon className="size-4" aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-xs font-semibold tracking-wide text-[oklch(0.5_0.13_62)] uppercase dark:text-warning">
          {title}
        </p>
        {correction && <p className="text-sm leading-snug font-medium">{correction}</p>}
        {said && (
          <p className="line-clamp-2 text-[0.8125rem] text-muted-foreground">
            {said.speaker ? `${said.speaker} said` : "Said"}: “{said.claim}”
          </p>
        )}
        <Button
          size="sm"
          variant="outline"
          onClick={onShow}
          className="mt-1.5 h-7 bg-card px-2.5 text-[0.8125rem]"
        >
          {showLabel}
          <ArrowRightIcon data-icon="inline-end" />
        </Button>
      </div>
      <Button
        variant="ghost"
        size="icon-xs"
        aria-label="Dismiss"
        onClick={onDismiss}
        className="shrink-0 text-muted-foreground hover:text-foreground"
      >
        <XIcon />
      </Button>
    </div>
  );
}
