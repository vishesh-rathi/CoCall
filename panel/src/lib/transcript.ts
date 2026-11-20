import type { Utterance } from "@/lib/api";

/**
 * The Utterances of both lists, each once (by id), in Transcript order. Live and stored
 * Utterances overlap when the Panel subscribes and then fetches, so merging must be idempotent.
 */
export function mergeUtterances(current: Utterance[], incoming: Utterance[]): Utterance[] {
  const byId = new Map(current.map((utterance) => [utterance.id, utterance]));
  for (const utterance of incoming) byId.set(utterance.id, utterance);
  return [...byId.values()].sort(
    (a, b) => Date.parse(a.started_at) - Date.parse(b.started_at) || a.id - b.id,
  );
}
