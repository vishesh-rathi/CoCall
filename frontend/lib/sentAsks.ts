// Questions put to Ask, kept past the page they were asked from: leaving a meeting and coming back
// before the answer is ready must still show it.

import { ask, type AskTurn } from "@/lib/api";

/** A question sent, until someone has seen how it went. */
export type SentAsk = { key: string; question: string; reply: Promise<AskTurn> };

const sent = new Map<string, SentAsk[]>();
let count = 0;

/** Ask is private: one person's questions mustn't show to the next to sign in on this tab. */
const conversation = (personId: string, meetingId: string) => `${personId}/${meetingId}`;

export function sendAsk(
  personId: string | undefined,
  meetingId: string,
  question: string,
): SentAsk {
  const asked = { key: `sent-${count++}`, question, reply: ask(meetingId, question) };
  if (personId !== undefined) {
    const id = conversation(personId, meetingId);
    sent.set(id, [...(sent.get(id) ?? []), asked]);
  }
  // Whoever is on the page handles a failure; with nobody there it waits, without a console error.
  asked.reply.catch(() => undefined);
  return asked;
}

/** The questions this person sent whose outcome they haven't seen, oldest first. */
export function unseenAsks(personId: string | undefined, meetingId: string): SentAsk[] {
  if (personId === undefined) return [];
  return sent.get(conversation(personId, meetingId)) ?? [];
}

export function markAskSeen(seen: SentAsk): void {
  for (const [id, asks] of sent) {
    const left = asks.filter((asked) => asked !== seen);
    if (left.length > 0) sent.set(id, left);
    else sent.delete(id);
  }
}
