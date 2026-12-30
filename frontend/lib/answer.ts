// An Ask's answer, read for display: the short Markdown it may hold (bold, bulleted and numbered
// lists) into plain blocks for React to render as text, so nothing in an answer is ever treated
// as HTML; and the Sources it rests on.

import type { AskCitation, AskTurn, AskWebSource } from "@/lib/api";

export type Span = { text: string; bold: boolean };
export type Block =
  | { kind: "paragraph"; lines: Span[][] }
  | { kind: "list"; ordered: boolean; start: number; items: Span[][] };

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*(\d+)[.)]\s+(.*)$/;

export function answerBlocks(answer: string): Block[] {
  const blocks: Block[] = [];
  // The block a line may join; a blank line closes it, so the next line starts a new one.
  let open: Block | undefined;
  for (const line of answer.split(/\r?\n/)) {
    if (line.trim() === "") {
      open = undefined;
      continue;
    }
    const bullet = BULLET.exec(line);
    const numbered = bullet ? null : NUMBERED.exec(line);
    const item = bullet?.[1] ?? numbered?.[2];
    if (item !== undefined) {
      const ordered = numbered !== null;
      if (open?.kind === "list" && open.ordered === ordered) {
        open.items.push(spans(item));
        continue;
      }
      open = {
        kind: "list",
        ordered,
        start: numbered ? Number(numbered[1]) : 1,
        items: [spans(item)],
      };
    } else if (open?.kind === "paragraph") {
      open.lines.push(spans(line));
      continue;
    } else {
      open = { kind: "paragraph", lines: [spans(line)] };
    }
    blocks.push(open);
  }
  return blocks;
}

/** `**bold**` (or `__bold__`) runs; any other Markdown is left as typed. */
function spans(line: string): Span[] {
  return line
    .split(/(\*\*[^*]+\*\*|__[^_]+__)/)
    .filter((part) => part !== "")
    .map((part) =>
      /^(\*\*|__).+\1$/.test(part)
        ? { text: part.slice(2, -2), bold: true }
        : { text: part, bold: false },
    );
}

/** What a note among an answer's Sources says: not found, found, heard in the call, or neither. */
export type NoteKey = "none" | "found" | "call" | "chat";

export type Source =
  | { kind: "note"; key: NoteKey; label: string; quiet?: boolean }
  | { kind: "material"; key: string; filename: string; citations: AskCitation[] }
  | { kind: "web"; key: string; source: AskWebSource };

/**
 * Where an answer came from, as the model reported it: the call, then each Material it cites,
 * then each web page it looked up.
 */
export function sourcesOf(turn: AskTurn): Source[] {
  if (!turn.found) {
    return [{ kind: "note", key: "none", label: "Not in the call or Materials", quiet: true }];
  }
  const citations = turn.citations ?? [];
  const web: Source[] = (turn.web_sources ?? []).map((source) => ({
    kind: "web",
    key: `web:${source.url}`,
    source,
  }));
  // Answers kept before CoCall reported its sources only know they were found.
  if (
    turn.from_transcript == null &&
    turn.materials == null &&
    citations.length === 0 &&
    web.length === 0
  ) {
    return [{ kind: "note", key: "found", label: "From the call or Materials" }];
  }
  const filenames = [...new Set([...(turn.materials ?? []), ...citations.map((c) => c.filename)])];
  const sources: Source[] = filenames.map((filename) => ({
    kind: "material",
    key: `material:${filename}`,
    filename,
    citations: citations.filter((c) => c.filename === filename),
  }));
  sources.push(...web);
  if (turn.from_transcript) sources.unshift({ kind: "note", key: "call", label: "In the call" });
  if (sources.length === 0) {
    return [{ kind: "note", key: "chat", label: "General reply", quiet: true }];
  }
  return sources;
}
