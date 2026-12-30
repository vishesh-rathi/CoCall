import type { Utterance, Verdict } from "@/lib/api";
import { sameJson } from "@/lib/same";

/**
 * The Utterances of both lists, each once (by id), in Transcript order. Live and stored
 * Utterances overlap when the frontend subscribes and then fetches, so merging must be idempotent.
 */
export const mergeUtterances = (current: Utterance[], incoming: Utterance[]) =>
  mergeById(current, incoming, (utterance) => Date.parse(utterance.started_at));

/** The Verdicts of both lists, each once (by id), oldest first; idempotent like the Utterances. */
export const mergeVerdicts = (current: Verdict[], incoming: Verdict[]) =>
  mergeById(current, incoming, (verdict) => verdict.id);

/**
 * `current` (already in order) with `incoming` added, or replacing items of the same id, ordered
 * by `position` then id. A live item usually comes after all the others, so it's appended unsorted.
 * An identical copy changes nothing, down to the objects, so nothing is drawn again for it.
 */
function mergeById<T extends { id: number }>(
  current: T[],
  incoming: T[],
  position: (item: T) => number,
): T[] {
  const byId = new Map(current.map((item) => [item.id, item]));
  // Strictly later only: a tie in position goes to the sort below, which breaks it by id.
  const before = (a: T, b: T) => position(a) < position(b);
  let last = current.at(-1);
  const appends = incoming.every((item) => {
    const after = !byId.has(item.id) && (!last || before(last, item));
    last = item;
    return after;
  });
  if (appends) return [...current, ...incoming];

  let changed = false;
  for (const item of incoming) {
    if (sameJson(byId.get(item.id), item)) continue;
    byId.set(item.id, item);
    changed = true;
  }
  if (!changed) return current;
  return [...byId.values()]
    .map((item) => ({ item, at: position(item) }))
    .sort((a, b) => a.at - b.at || a.item.id - b.item.id)
    .map(({ item }) => item);
}

/**
 * `next`, a whole re-read of `current`, with each item that didn't change kept as the object it
 * was: `current` itself when none did.
 */
export function keepUnchanged<T extends { id: number }>(current: T[], next: T[]): T[] {
  const byId = new Map(current.map((item) => [item.id, item]));
  const kept = next.map((item) => {
    const known = byId.get(item.id);
    return known && sameJson(known, item) ? known : item;
  });
  const unchanged = kept.length === current.length && kept.every((item, i) => item === current[i]);
  return unchanged ? current : kept;
}

/** Each Utterance's Verdicts, by Utterance id. */
export function verdictsByUtterance(verdicts: Verdict[]): Map<number, Verdict[]> {
  const byUtterance = new Map<number, Verdict[]>();
  for (const verdict of verdicts) {
    const judged = byUtterance.get(verdict.utterance_id);
    if (judged) judged.push(verdict);
    else byUtterance.set(verdict.utterance_id, [verdict]);
  }
  return byUtterance;
}

/** The DOM id of an Utterance's row in the Transcript, for jumping to it. */
export const utteranceAnchor = (utteranceId: number) => `utterance-${utteranceId}`;

/** Consecutive Utterances by the same speaker, as one turn each; the Agent is never a participant. */
export function groupTurns(utterances: Utterance[]): Utterance[][] {
  const turns: Utterance[][] = [];
  for (const utterance of utterances) {
    const current = turns.at(-1);
    if (current && sameSpeaker(current[0]!, utterance)) current.push(utterance);
    else turns.push([utterance]);
  }
  return turns;
}

const sameSpeaker = (a: Utterance, b: Utterance) =>
  a.speaker_key === b.speaker_key && a.speaker === b.speaker && a.by_agent === b.by_agent;

/** How long a line a Correction jumped to stays outlined. */
const LOCATED_FOR_MS = 2600;

/**
 * Scrolls the Transcript to the Utterance, focuses it, flashes it and outlines it for a moment,
 * so the eye finds it. Only this outlines a line: clicking in the Transcript never does.
 */
export function jumpToUtterance(utteranceId: number) {
  const row = document.getElementById(utteranceAnchor(utteranceId));
  if (!row) return;
  row.scrollIntoView({ behavior: "smooth", block: "center" });
  const clear = () => {
    delete row.dataset.located;
    row.removeEventListener("blur", clear);
  };
  const locate = () => {
    row.focus({ preventScroll: true });
    row.dataset.located = "";
    row.addEventListener("blur", clear);
  };
  locate();
  // A toast that had focus hands it back to whatever held it before as focus leaves the toast
  // (sonner), such as a tab clicked earlier: take it back once that has happened.
  setTimeout(() => {
    if (document.activeElement !== row && row.isConnected) locate();
  });
  setTimeout(clear, LOCATED_FOR_MS);
  row.animate?.(
    [
      {
        backgroundColor: "color-mix(in oklch, var(--warning) 22%, transparent)",
      },
      { backgroundColor: "transparent" },
    ],
    { duration: 1800, easing: "ease-out" },
  );
}

/** The Corrections the page shows, in the order said: Contradicted Verdicts whose Utterance is
 * in the Transcript. */
export function shownCorrections(verdicts: Verdict[], utterances: Utterance[]): Verdict[] {
  // In the order they were said (utterances are in Transcript order), so "newest" is the latest.
  const position = new Map(utterances.map((utterance, index) => [utterance.id, index]));
  return verdicts
    .filter((verdict) => verdict.outcome === "contradicted" && position.has(verdict.utterance_id))
    .sort((a, b) => position.get(a.utterance_id)! - position.get(b.utterance_id)! || a.id - b.id);
}
