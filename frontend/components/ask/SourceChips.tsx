import {
  ArrowUpRightIcon,
  ChevronDownIcon,
  FileTextIcon,
  GlobeIcon,
  type LucideIcon,
} from "lucide-react";

import type { AskCitation, AskWebSource } from "@/lib/api";
import { cn } from "@/lib/utils";

const CHIP =
  "inline-flex h-6 max-w-full items-center gap-1.5 rounded-full border px-2.5 text-xs font-medium transition-colors";

export function NoteChip({
  icon: Icon,
  label,
  quiet,
}: {
  icon: LucideIcon;
  label: string;
  quiet?: boolean;
}) {
  return (
    <span
      className={cn(
        CHIP,
        quiet
          ? "border-dashed border-border text-muted-foreground"
          : "border-border bg-card text-foreground/80 dark:bg-white/[0.03]",
      )}
    >
      <Icon
        className={cn("size-3 shrink-0", quiet ? "text-muted-foreground" : "text-brand-ink")}
        aria-hidden="true"
      />
      <span className="truncate">{label}</span>
    </span>
  );
}

/** A web page the answer rests on: its site, opening the page itself in a new tab. */
export function WebChip({ source }: { source: AskWebSource }) {
  const when = source.published ? ` · ${source.published}` : "";
  return (
    <a
      href={source.url}
      target="_blank"
      rel="noopener noreferrer nofollow"
      title={`${source.title || source.site}${when}. From the web: check it before relying on it.`}
      className={cn(
        CHIP,
        "border-border bg-card pr-2 text-foreground/80 outline-none hover:border-foreground/20 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/60 dark:bg-white/[0.03]",
      )}
    >
      <GlobeIcon className="size-3 shrink-0 text-brand-ink" aria-hidden="true" />
      <span className="truncate">{source.site}</span>
      <span className="sr-only"> (web page, opens in a new tab)</span>
      <ArrowUpRightIcon className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
    </a>
  );
}

export function MaterialChip({
  filename,
  citations,
  open,
  controls,
  onToggle,
}: {
  filename: string;
  citations: AskCitation[];
  open: boolean;
  controls: string;
  onToggle: () => void;
}) {
  const content = (
    <>
      <FileTextIcon className="size-3 shrink-0 text-brand-ink" aria-hidden="true" />
      <span className="truncate">{filename}</span>
    </>
  );
  if (citations.length === 0) {
    return (
      <span
        title={`From the Material ${filename}`}
        className={cn(CHIP, "border-border bg-card text-foreground/80 dark:bg-white/[0.03]")}
      >
        {content}
      </span>
    );
  }
  const only = citations.length === 1 ? citations[0]!.location : "";
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={open ? controls : undefined}
      title={open ? "Hide the passages" : "Show the passages the answer cites"}
      onClick={onToggle}
      className={cn(
        CHIP,
        "cursor-pointer pr-2 outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
        open
          ? "border-brand/30 bg-brand-soft/60 text-foreground"
          : "border-border bg-card text-foreground/80 hover:border-foreground/20 hover:text-foreground dark:bg-white/[0.03]",
      )}
    >
      {content}
      <span className="tabular shrink-0 text-muted-foreground">
        {only ? ` · ${only}` : citations.length > 1 ? ` · ${citations.length}` : ""}
      </span>
      <ChevronDownIcon
        className={cn(
          "size-3 shrink-0 text-muted-foreground transition-transform duration-200",
          open && "rotate-180",
        )}
        aria-hidden="true"
      />
    </button>
  );
}
