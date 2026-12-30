// Deleted Meetings and Materials wait in the Trash before they're purged for good (ADR 0014).

const DAY_MS = 24 * 60 * 60 * 1000;

/** Copies made before a deletion are the services' to keep or delete, not CoCall's. */
export const OUTSIDE_THE_PURGE =
  "Copies already sent to Sarvam, OpenRouter, Recall and TinyFish are outside that.";

/** The privacy notice wherever something is deleted. */
export const PURGE_NOTICE = `Deleted items are purged for good after 7 days. ${OUTSIDE_THE_PURGE}`;

/** "3 days left" until `purgeAt`; "Less than a day left" on the last day. */
export function daysLeft(purgeAt: string, now = Date.now()): string {
  const days = Math.floor((new Date(purgeAt).getTime() - now) / DAY_MS);
  if (days < 1) return "Less than a day left";
  return `${days} ${days === 1 ? "day" : "days"} left`;
}
