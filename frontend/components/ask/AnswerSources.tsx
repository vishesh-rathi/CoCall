"use client";

import {
  ArrowUpRightIcon,
  FileTextIcon,
  type LucideIcon,
  MessageCircleIcon,
  MicIcon,
  QuoteIcon,
  SearchXIcon,
} from "lucide-react";
import { useId, useState } from "react";

import { MaterialChip, NoteChip, WebChip } from "@/components/ask/SourceChips";
import { type NoteKey, type Source, sourcesOf } from "@/lib/answer";
import { type AskCitation, type AskTurn, materialFileLabel, materialFileUrl } from "@/lib/api";

const NOTE_ICONS: Record<NoteKey, LucideIcon> = {
  none: SearchXIcon,
  found: FileTextIcon,
  call: MicIcon,
  chat: MessageCircleIcon,
};

/**
 * The answer's Sources as one row of tags. A Material's tag opens the passages the answer cites
 * from it, one Material at a time, beneath the row.
 */
export function AnswerSources({ meetingId, turn }: { meetingId: string; turn: AskTurn }) {
  const sources = sourcesOf(turn);
  const [openKey, setOpenKey] = useState<string | null>(null);
  const panelId = useId();
  const open = sources.find(
    (s): s is Extract<Source, { kind: "material" }> =>
      s.kind === "material" && s.key === openKey && s.citations.length > 0,
  );

  return (
    <div className="pt-1">
      <ul aria-label="Sources" className="flex flex-wrap items-center gap-1.5">
        {sources.map((source) => (
          <li key={source.key} className="max-w-full min-w-0">
            {source.kind === "note" ? (
              <NoteChip icon={NOTE_ICONS[source.key]} label={source.label} quiet={source.quiet} />
            ) : source.kind === "web" ? (
              <WebChip source={source.source} />
            ) : (
              <MaterialChip
                filename={source.filename}
                citations={source.citations}
                open={open?.key === source.key}
                controls={panelId}
                onToggle={() => setOpenKey((key) => (key === source.key ? null : source.key))}
              />
            )}
          </li>
        ))}
      </ul>
      {open && (
        <ul
          id={panelId}
          aria-label="Citations"
          className="mt-2 animate-in divide-y divide-border/70 overflow-hidden rounded-xl border bg-faint/60 fade-in-0 slide-in-from-top-1 dark:bg-white/[0.025]"
        >
          {open.citations.map((citation, index) => (
            <li key={index}>
              <Passage meetingId={meetingId} citation={citation} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** One cited passage: where in the Material, the words, and a link to the original there. */
function Passage({ meetingId, citation }: { meetingId: string; citation: AskCitation }) {
  const { filename, location, passage, material_id: materialId } = citation;
  return (
    <figure className="space-y-2 px-3.5 py-3">
      <figcaption className="flex items-center gap-2 text-xs">
        {/* The tag above names the Material; screen readers and copied text get it here too. */}
        <span className="sr-only">{filename}</span>
        <span className="inline-flex shrink-0 items-center gap-1 rounded-md bg-muted px-1.5 py-px text-[0.6875rem] font-medium text-muted-foreground">
          <QuoteIcon className="size-2.5" aria-hidden="true" />
          {location ? <span className="tabular">{location}</span> : "Passage"}
        </span>
        <a
          href={materialFileUrl(meetingId, materialId, location)}
          target="_blank"
          rel="noopener noreferrer"
          className="ml-auto inline-flex shrink-0 items-center gap-0.5 rounded font-medium text-brand-ink underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/60"
        >
          {materialFileLabel(location)}
          <ArrowUpRightIcon className="size-3" aria-hidden="true" />
        </a>
      </figcaption>
      <blockquote className="line-clamp-6 text-[0.8125rem] leading-relaxed whitespace-pre-line text-muted-foreground">
        {passage}
      </blockquote>
    </figure>
  );
}
