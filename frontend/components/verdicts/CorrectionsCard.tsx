"use client";

import {
  ArrowUpRightIcon,
  BellIcon,
  BellOffIcon,
  CheckCheckIcon,
  CircleAlertIcon,
  FileTextIcon,
  GlobeIcon,
  QuoteIcon,
  ShieldCheckIcon,
} from "lucide-react";

import { useEffect, useRef } from "react";

import { EmptyState } from "@/components/common/EmptyState";
import { AiNote } from "@/components/common/AiNote";
import { SideCard } from "@/components/panel/SideCard";
import { SpeakerAvatar } from "@/components/common/SpeakerAvatar";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { citationLabel } from "@/lib/citations";
import type { DesktopAlerts } from "@/lib/corrections";
import type { Utterance, Verdict } from "@/lib/api";
import { formatIst } from "@/lib/time";
import { cn } from "@/lib/utils";

type Props = {
  /** Oldest first; shown newest first. */
  corrections: Verdict[];
  utterances: Utterance[];
  unread: Set<number>;
  onOpen: (correction: Verdict) => void;
  onMarkAllRead: () => void;
  desktopAlerts: DesktopAlerts;
  onToggleDesktopAlerts: () => void;
};

/**
 * The meeting's Corrections, newest first, unread ones marked; each jumps to the line it corrects.
 */
export function CorrectionsCard({
  corrections,
  utterances,
  unread,
  onOpen,
  onMarkAllRead,
  desktopAlerts,
  onToggleDesktopAlerts,
}: Props) {
  const said = new Map(utterances.map((u) => [u.id, u]));
  const newestFirst = [...corrections].reverse();
  const list = useRef<HTMLUListElement>(null);
  const newest = newestFirst[0]?.id;

  // A new Correction goes to the top of the list: bring it into view if the panel was scrolled.
  // Only the panel moves: scrolling the page would pull a reader away from the Transcript.
  useEffect(() => {
    const panel = list.current?.closest("[role=tabpanel]");
    panel?.scrollTo?.({ top: 0, behavior: "smooth" });
  }, [newest]);

  return (
    <SideCard
      title="Corrections"
      id="corrections-heading"
      aside={
        <span className="flex items-center gap-1">
          {unread.size > 0 ? (
            <span className="tabular rounded-full bg-warning/20 px-2 py-0.5 text-xs font-semibold text-[oklch(0.5_0.13_60)] dark:text-warning">
              {unread.size} new
            </span>
          ) : (
            corrections.length > 0 && (
              <span className="tabular px-1 text-xs text-muted-foreground">
                {corrections.length}
              </span>
            )
          )}
          <DesktopAlertsToggle state={desktopAlerts} onToggle={onToggleDesktopAlerts} />
        </span>
      }
    >
      {newestFirst.length === 0 ? (
        <EmptyState icon={ShieldCheckIcon} title="All clear so far" tone="positive">
          No Corrections. Claims are checked against your Materials as they&apos;re said, and
          you&apos;re alerted the moment one is contradicted.
        </EmptyState>
      ) : (
        <>
          <ul ref={list} aria-labelledby="corrections-heading" className="space-y-2.5">
            {newestFirst.map((correction) => (
              <li key={correction.id}>
                <CorrectionItem
                  correction={correction}
                  said={said.get(correction.utterance_id)}
                  unread={unread.has(correction.id)}
                  onOpen={() => onOpen(correction)}
                />
              </li>
            ))}
          </ul>
          {unread.size > 0 && (
            <Button
              variant="ghost"
              size="sm"
              onClick={onMarkAllRead}
              className="mt-3 -mb-1.5 w-full text-muted-foreground hover:text-foreground"
            >
              <CheckCheckIcon data-icon="inline-start" />
              Mark all as read
            </Button>
          )}
        </>
      )}
      <AiNote className="mt-4 border-t pt-3">
        Corrections are AI-checked and can be wrong. Open the source before acting on one.
      </AiNote>
    </SideCard>
  );
}

type Cited = { source: string; citation: NonNullable<Verdict["findings"][number]["citation"]> };

/**
 * One Correction: who said it and when, the Claim as said, then what the Sources say instead and
 * which Sources say so. An unread one carries an amber edge.
 */
function CorrectionItem({
  correction,
  said,
  unread,
  onOpen,
}: {
  correction: Verdict;
  said: Utterance | undefined;
  unread: boolean;
  onOpen: () => void;
}) {
  const cited = correction.findings.flatMap(({ source, citation }) =>
    citation ? [{ source, citation }] : [],
  );
  return (
    <button
      type="button"
      onClick={onOpen}
      className={cn(
        "group/item relative w-full overflow-hidden rounded-xl border p-3.5 text-left shadow-xs transition-[border-color,background-color,box-shadow] duration-200 outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
        unread
          ? "border-warning/35 bg-warning/[0.035] dark:border-warning/25 dark:bg-warning/[0.04]"
          : "bg-card dark:bg-white/[0.02]",
        "hover:border-foreground/15 hover:shadow-sm",
      )}
    >
      {unread && (
        <span aria-hidden="true" className="absolute inset-y-0 left-0 w-[3px] bg-warning" />
      )}
      <span className="flex items-center gap-2.5">
        {said ? (
          <SpeakerAvatar name={said.speaker} size="sm" className="size-7 text-[0.625rem]" />
        ) : (
          <span className="grid size-7 shrink-0 place-items-center rounded-full bg-muted text-muted-foreground">
            <QuoteIcon className="size-3.5" aria-hidden="true" />
          </span>
        )}
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="truncate text-[0.8125rem] leading-tight font-semibold text-foreground">
            {said?.speaker ?? "Claim"}
          </span>
          {said && (
            <time
              dateTime={said.started_at}
              className="tabular mt-0.5 truncate text-[0.6875rem] leading-tight text-muted-foreground"
            >
              {formatIst(said.started_at)}
            </time>
          )}
        </span>
        {unread ? (
          <span className="shrink-0 rounded-full bg-warning/20 px-2 py-0.5 text-[0.6875rem] font-semibold text-[oklch(0.5_0.13_60)] dark:text-warning">
            New
          </span>
        ) : (
          <ArrowUpRightIcon
            className="size-4 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover/item:opacity-100 group-focus-visible/item:opacity-100"
            aria-hidden="true"
          />
        )}
      </span>
      <span className="mt-3 block border-l-2 border-border pl-3 text-[0.8125rem] leading-relaxed text-muted-foreground">
        <span className="line-clamp-2">“{correction.claim}”</span>
      </span>
      <SourcesSay correction={correction.correction} cited={cited} />
    </button>
  );
}

const DESKTOP_ALERTS_TIP: Record<DesktopAlerts, string> = {
  on: "Desktop notifications on: you're notified of Corrections while this tab is in the background",
  off: "Turn on desktop notifications for Corrections while this tab is in the background",
  blocked:
    "Desktop notifications are blocked for this site; allow notifications in your browser's site settings",
  unsupported: "This browser can't show desktop notifications",
};

function DesktopAlertsToggle({ state, onToggle }: { state: DesktopAlerts; onToggle: () => void }) {
  const on = state === "on";
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        {/* A span keeps the tooltip working while the button is disabled. */}
        <span>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={on ? "Turn off desktop notifications" : "Turn on desktop notifications"}
            aria-pressed={on}
            disabled={state === "blocked" || state === "unsupported"}
            onClick={onToggle}
            className={cn(on ? "text-brand-ink" : "text-muted-foreground hover:text-foreground")}
          >
            {on ? <BellIcon /> : <BellOffIcon />}
          </Button>
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-64">{DESKTOP_ALERTS_TIP[state]}</TooltipContent>
    </Tooltip>
  );
}

/** What the Sources say instead of the Claim, and which of them say so. */
function SourcesSay({ correction, cited }: { correction: Verdict["correction"]; cited: Cited[] }) {
  return (
    <span className="mt-2.5 block rounded-lg bg-warning/[0.09] p-3 ring-1 ring-warning/25 ring-inset dark:bg-warning/[0.07] dark:ring-warning/20">
      <span className="flex items-center gap-1.5 text-[0.6875rem] font-semibold tracking-wide text-[oklch(0.5_0.13_60)] uppercase dark:text-warning">
        <CircleAlertIcon className="size-3.5" aria-hidden="true" />
        {cited.length > 0 && cited.every(({ source }) => source === "web")
          ? "Trusted Sources say"
          : "Your Materials say"}
      </span>
      <span className="mt-1.5 block text-sm leading-snug font-medium text-foreground">
        {correction}
      </span>
      {cited.length > 0 && (
        <span className="mt-2.5 block space-y-2.5">
          {/* Each Citation: the words it quotes, then the Material or site they're from. */}
          {cited.map(({ source, citation }) => {
            const Icon = citation.kind === "web" ? GlobeIcon : FileTextIcon;
            return (
              <span key={source} className="block space-y-1.5">
                {citation.quote && (
                  <span
                    data-testid="citation-quote"
                    className="block border-l-2 border-warning/40 pl-2 text-xs leading-relaxed text-foreground/80"
                  >
                    <span className="line-clamp-2">“{citation.quote}”</span>
                  </span>
                )}
                <span className="inline-flex h-6 max-w-full items-center gap-1.5 rounded-md border border-border/80 bg-card/80 px-2 text-xs font-medium text-foreground/75 dark:bg-white/[0.04]">
                  <Icon className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                  <span className="truncate">{citationLabel(citation)}</span>
                </span>
              </span>
            );
          })}
        </span>
      )}
    </span>
  );
}
