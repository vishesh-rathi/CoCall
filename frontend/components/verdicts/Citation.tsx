import {
  ChevronDownIcon,
  ExternalLinkIcon,
  FileTextIcon,
  GlobeIcon,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import {
  materialFileLabel,
  materialFileUrl,
  type MaterialCitation,
  type WebCitation,
} from "@/lib/api";
import { splitAtQuote } from "@/lib/citations";

/** What a Finding rests on, named in one line that opens to the passage or page. */
export function CitationItem({
  meetingId,
  citation,
  open,
}: {
  meetingId: string;
  citation: MaterialCitation | WebCitation;
  /** Shown opened at first. */
  open?: boolean;
}) {
  return citation.kind === "web" ? (
    <WebCitationItem citation={citation} open={open} />
  ) : (
    <MaterialCitationItem meetingId={meetingId} citation={citation} open={open} />
  );
}

/** The Material and where in it; opens to the passage and a link to the original at that page. */
function MaterialCitationItem({
  meetingId,
  citation,
  open,
}: {
  meetingId: string;
  citation: MaterialCitation;
  open?: boolean;
}) {
  const { material_id: materialId, location } = citation;
  return (
    <Expandable
      icon={FileTextIcon}
      open={open}
      label={
        <>
          <span className="truncate">{citation.filename}</span>
          {/* The leading space reads in copied text; the flex gap spaces it on screen. */}
          {location && <span className="shrink-0">{` · ${location}`}</span>}
        </>
      }
    >
      <blockquote className="border-l-2 border-border pl-3 whitespace-pre-line">
        <Passage passage={citation.passage} quote={citation.quote} />
      </blockquote>
      {materialId && (
        <ExternalLink href={materialFileUrl(meetingId, materialId, location)}>
          {materialFileLabel(location)}
        </ExternalLink>
      )}
    </Expandable>
  );
}

/** The site; opens to a link to the page, the words quoted, its date and why it's trusted. */
function WebCitationItem({ citation, open }: { citation: WebCitation; open?: boolean }) {
  return (
    <Expandable
      icon={GlobeIcon}
      open={open}
      label={<span className="truncate">{citation.domain}</span>}
    >
      <ExternalLink href={citation.url}>{citation.title || citation.url}</ExternalLink>
      <blockquote className="border-l-2 border-border pl-3">
        &ldquo;{citation.quote}&rdquo;
      </blockquote>
      <p className="text-xs">
        {citation.published && <>Dated {citation.published} · </>}
        Trusted: {citation.trust_reason}
      </p>
    </Expandable>
  );
}

/** The passage with the quote marked; a quote the passage doesn't hold is shown after it. */
function Passage({ passage, quote }: { passage: string; quote: string }) {
  if (!quote) return passage;
  const split = splitAtQuote(passage, quote);
  if (!split) {
    return (
      <>
        {passage}
        <span className="mt-1.5 block font-medium text-foreground">&ldquo;{quote}&rdquo;</span>
      </>
    );
  }
  return (
    <>
      {split.before}
      <mark className="rounded-sm bg-brand-soft box-decoration-clone px-0.5 text-foreground">
        {split.quote}
      </mark>
      {split.after}
    </>
  );
}

function Expandable({
  icon: Icon,
  label,
  open,
  children,
}: {
  icon: LucideIcon;
  label: ReactNode;
  open?: boolean;
  children: ReactNode;
}) {
  return (
    <details open={open} className="group/citation min-w-0">
      <summary className="inline-flex h-6 max-w-full cursor-pointer list-none items-center gap-1.5 rounded-full border border-border bg-card px-2.5 text-xs font-medium text-foreground/75 transition-colors outline-none group-open/citation:border-brand/30 group-open/citation:bg-brand-soft/60 hover:border-foreground/20 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/60 dark:bg-white/[0.03] [&::-webkit-details-marker]:hidden">
        <Icon className="size-3.5 shrink-0" aria-hidden="true" />
        {label}
        <span className="sr-only group-open/citation:hidden"> · show</span>
        <ChevronDownIcon
          className="size-3 shrink-0 opacity-70 transition-transform duration-200 group-open/citation:rotate-180"
          aria-hidden="true"
        />
      </summary>
      <div className="mt-2 animate-in space-y-2 rounded-xl border bg-faint/60 px-3.5 py-3 text-[0.8125rem] leading-relaxed text-muted-foreground fade-in-0 slide-in-from-top-1 dark:bg-white/[0.025]">
        {children}
      </div>
    </details>
  );
}

/** Opens in a new tab, telling the page nothing about CoCall. */
function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex max-w-full items-center gap-1 text-xs font-medium text-brand-ink underline-offset-2 hover:underline"
    >
      <span className="truncate">{children}</span>
      <ExternalLinkIcon className="size-3 shrink-0" aria-hidden="true" />
    </a>
  );
}
