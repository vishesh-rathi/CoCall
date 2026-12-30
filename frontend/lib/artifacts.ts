// Artifacts the Owner and Delegates ask CoCall to write from the meeting (ADR 0019).

import type {
  Artifact,
  ArtifactColumn,
  ArtifactKind,
  ArtifactLength,
  ArtifactRequest,
  ArtifactSource,
  ArtifactVersion,
  ColumnType,
  DeckOutline,
} from "@/lib/api";
import { pickedFileProblem } from "@/lib/files";

/** What a request or a Revision may say, as the backend allows. */
export const MAX_REQUEST_CHARS = 500;

type LengthChoice = { value: ArtifactLength; label: string; ceiling: string };

/**
 * The lengths asked up front, each a ceiling on the pages a document fills or the slides a Deck
 * holds: shorter when the sources hold less, never longer (ADR 0019, ADR 0021).
 */
const LENGTHS: Record<"document" | "deck", LengthChoice[]> = {
  document: [
    { value: "short", label: "Short", ceiling: "Up to 1 page" },
    { value: "standard", label: "Standard", ceiling: "Up to 3 pages" },
    { value: "detailed", label: "Detailed", ceiling: "Up to 6 pages" },
  ],
  deck: [
    { value: "short", label: "Short", ceiling: "Up to 6 slides" },
    { value: "standard", label: "Standard", ceiling: "Up to 12 slides" },
    { value: "detailed", label: "Detailed", ceiling: "Up to 20 slides" },
  ],
};

/** The lengths a kind is asked for; a Spreadsheet has none, its sources deciding its rows. */
export const lengthsFor = (kind: ArtifactKind): LengthChoice[] =>
  kind === "deck" ? LENGTHS.deck : LENGTHS.document;

/** What an Artifact may be written from, in the order offered and sent. */
export const SOURCES: { value: ArtifactSource; label: string }[] = [
  { value: "transcript", label: "Transcript so far" },
  { value: "shareable", label: "Shareable Materials" },
  { value: "internal", label: "Internal Materials" },
];

/** The New Artifact form as filled in; the fields its `kind` doesn't take are ignored. */
export type ArtifactDraft = {
  kind: ArtifactKind;
  request: string;
  sources: ReadonlySet<ArtifactSource>;
  columns: ArtifactColumn[];
  outline: DeckOutline | null;
  theme: string;
  length: ArtifactLength;
};

/** What the form still needs before it can be sent, or null. */
export function draftProblem({ kind, request, sources, columns }: ArtifactDraft): string | null {
  if (!request.trim()) return "Say what it should be.";
  if (kind === "spreadsheet" && columns.length === 0) return "Add at least one column.";
  if (sources.size === 0) return "Tick at least one thing to use.";
  return null;
}

/** Whether enough has been entered for what's missing to be worth saying. */
export function draftStarted({ kind, request, columns }: ArtifactDraft): boolean {
  return request.length > 0 || (kind === "spreadsheet" && columns.length > 0);
}

export function artifactRequest(draft: ArtifactDraft): ArtifactRequest {
  const { kind, columns, outline, theme, length } = draft;
  const shared = {
    request: draft.request.trim(),
    sources: SOURCES.map((s) => s.value).filter((s) => draft.sources.has(s)),
  };
  if (kind === "spreadsheet") return { ...shared, kind, columns };
  if (kind === "document") return { ...shared, kind, length };
  return outline ? { ...shared, kind, outline, theme } : { ...shared, kind, length, theme };
}

/** The most slides a Deck's Outline may ask for. */
export const MAX_OUTLINE_SLIDES = 20;

/** The file types an Outline may be, as the backend reads them. */
export const OUTLINE_FILE_TYPES = ".docx,.pdf,.pptx,.md,.txt";

/** Why a picked file can't be an Outline, or null if it may go. */
export const outlineFileProblem = (file: File) =>
  pickedFileProblem(file, {
    accept: OUTLINE_FILE_TYPES,
    unreadable: (name) =>
      `CoCall can't read “${name}” as an Outline. Upload a Word, PDF, PowerPoint, text or Markdown file.`,
    limit: { megabytes: 5, as: "an Outline" },
  });

/** What a Spreadsheet's columns may be, as the backend allows. */
export const COLUMN_LIMITS = {
  name: 60,
  description: 300,
  options: 30,
  option: 60,
} as const;

export const COLUMN_TYPES: { value: ColumnType; label: string; example: string }[] = [
  { value: "text", label: "Text", example: "Acme Logistics" },
  { value: "number", label: "Number", example: "1,250" },
  { value: "currency", label: "Currency", example: "₹40,00,000" },
  { value: "percentage", label: "Percentage", example: "12.5%" },
  { value: "date", label: "Date", example: "5 Dec 2026" },
  { value: "boolean", label: "Yes / No", example: "Yes" },
  { value: "enum", label: "Enum", example: "Set options" },
];

export const columnTypeLabel = (type: ColumnType) =>
  COLUMN_TYPES.find((t) => t.value === type)?.label ?? type;

export type ColumnField = "name" | "options" | "description";

/**
 * What stops `column` being saved among `others` (the sheet's other columns), by field, each
 * as a sentence to show; empty when it can be.
 */
export function columnProblems(
  column: ArtifactColumn,
  others: ArtifactColumn[],
): Partial<Record<ColumnField, string>> {
  const problems: Partial<Record<ColumnField, string>> = {};
  const name = column.name.trim();
  if (!name) problems.name = "Give the column a name.";
  else if (/[[\]{}]/.test(name)) problems.name = "A column name can't contain brackets or braces.";
  else if (others.some((other) => other.name.trim().toLowerCase() === name.toLowerCase())) {
    problems.name = "Another column already has this name.";
  }
  if (column.type === "enum" && column.options.length < 2) {
    problems.options = "Add at least two options.";
  }
  if (!column.description.trim()) problems.description = "Describe what the column holds.";
  return problems;
}

/** `option` added to `options` when it is new and fits; otherwise `options` unchanged. */
export function withOption(options: string[], option: string): string[] {
  const added = option.trim().slice(0, COLUMN_LIMITS.option);
  if (!added || options.length >= COLUMN_LIMITS.options) return options;
  if (options.some((o) => o.toLowerCase() === added.toLowerCase())) return options;
  return [...options, added];
}

export const STATUS_LABELS: Record<ArtifactVersion["status"], string> = {
  queued: "Queued",
  writing: "Writing",
  ready: "Ready",
  failed: "Failed",
};

export const INTERNAL_WARNING = "Includes Internal Materials. Review before sharing.";

export const inProgress = (artifact: Artifact) =>
  artifact.versions[0]!.status === "queued" || artifact.versions[0]!.status === "writing";

/** Versions only move forward: more of them, or the latest further along, is newer. */
function progress(artifact: Artifact): number {
  const step = { queued: 0, writing: 1, ready: 2, failed: 2 }[artifact.versions[0]!.status];
  return artifact.versions.length * 3 + step;
}

/** The newer of two copies of one Artifact: a live push and a listing can arrive in any order. */
export function newer(a: Artifact, b: Artifact): Artifact {
  return progress(b) > progress(a) ? b : a;
}

/**
 * The listed Artifacts with whatever was pushed live since, newest first. A pushed one not
 * listed (just requested, perhaps by someone else, or listed by a request that left before it
 * existed) joins them, unless it was moved to the Trash here.
 */
export function withLive(
  listed: Artifact[],
  live: Record<string, Artifact>,
  trashed: ReadonlySet<string>,
): Artifact[] {
  const merged = new Map(listed.map((artifact) => [artifact.id, artifact]));
  for (const pushed of Object.values(live)) {
    const known = merged.get(pushed.id);
    if (known) merged.set(pushed.id, newer(known, pushed));
    else if (!trashed.has(pushed.id)) merged.set(pushed.id, pushed);
  }
  return [...merged.values()].sort((a, b) => b.created_at.localeCompare(a.created_at));
}

/** "2 figures to check", for a Version's Unsupported Figures; null with none. */
export function figuresToCheck(count: number): string | null {
  if (count === 0) return null;
  return `${count} ${count === 1 ? "figure" : "figures"} to check`;
}

/** What an Artifact is called in the list: its latest title once written, else the request. */
export function artifactName(artifact: Artifact): string {
  return artifact.versions.find((v) => v.title)?.title ?? artifact.request;
}

/** Amber text readable on the card in both themes, for what to review before sending. */
export const REVIEW_INK = "text-[oklch(0.5_0.12_62)] dark:text-[oklch(0.84_0.12_80)]";
