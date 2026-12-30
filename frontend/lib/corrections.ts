// When and how the Owner and Delegates are told about Corrections; the hook that shows the toasts,
// notifications and tab title only carries this out.

import type { Utterance, Verdict } from "@/lib/api";

/** The ids of the Corrections read, as kept in this browser; anything unreadable counts as none. */
export function readIds(stored: string | null): Set<number> {
  try {
    const parsed: unknown = JSON.parse(stored ?? "null");
    return new Set(Array.isArray(parsed) ? parsed.filter((id) => typeof id === "number") : []);
  } catch {
    return new Set();
  }
}

/** What to keep once `ids` are read too. */
export const withRead = (stored: string | null, ids: number[]) =>
  JSON.stringify([...new Set([...readIds(stored), ...ids])]);

/** What to keep once `ids` are unread again, their Corrections having changed. */
export const withoutRead = (stored: string | null, ids: number[]) =>
  JSON.stringify([...readIds(stored)].filter((id) => !ids.includes(id)));

/** What each Correction announced on this page said, by id. */
export type Announced = ReadonlyMap<number, string | null>;

/** Something to tell the reader: the unread Corrections waiting from before, or one just in. */
export type Announcement =
  | { kind: "waiting"; waiting: Verdict[] }
  | { kind: "arrived"; correction: Verdict; speaker: string | undefined };

/**
 * What to announce now, given what was announced so far on this page (null before the first time).
 * Nothing until everything stored before the page opened is in; then the unread Corrections
 * already there are summed up in one announcement, and each one after is announced on its own,
 * once (a reconnect's catch-up included, as those are news to this reader too), and again if it
 * comes to say something else.
 */
export function announcements({
  announced,
  corrections,
  read,
  utterances,
  ready,
}: {
  announced: Announced | null;
  corrections: Verdict[];
  read: ReadonlySet<number>;
  utterances: Utterance[];
  ready: boolean;
}): { announced: Announced | null; news: Announcement[] } {
  if (!ready) return { announced, news: [] };
  const shown = corrections.map(({ id, correction }) => [id, correction] as const);
  if (announced === null) {
    const waiting = corrections.filter((correction) => !read.has(correction.id));
    return {
      announced: new Map(shown),
      news: waiting.length > 0 ? [{ kind: "waiting", waiting }] : [],
    };
  }
  const news: Announcement[] = corrections
    .filter(({ id, correction }) => !announced.has(id) || announced.get(id) !== correction)
    .map((correction) => ({
      kind: "arrived",
      correction,
      speaker: utterances.find((utterance) => utterance.id === correction.utterance_id)?.speaker,
    }));
  return { announced: new Map([...announced, ...shown]), news };
}

/** The wording of the one alert for Corrections waiting from before; Show opens the newest. */
export function waitingAlert(waiting: Verdict[]) {
  const many = waiting.length > 1;
  return {
    title: many
      ? `${waiting.length} Corrections you haven't seen`
      : "A Correction you haven't seen",
    correction: many ? null : waiting[0]!.correction,
    showLabel: many ? "Show the latest" : "Show in Transcript",
    newest: waiting.at(-1)!,
  };
}

/**
 * A desktop notification only nudges the reader to the Panel: it never holds the Claim, the
 * Correction or a quote, since the OS may show it on a screen shared in the call (ADR 0003).
 */
export const DESKTOP_NOTIFICATION = {
  title: "CoCall",
  body: "New correction in your panel",
} as const;

export type DesktopAlerts = "unsupported" | "blocked" | "off" | "on";

/** Desktop notifications are on only when the reader turned them on and the browser allows them. */
export function desktopAlerts(
  permission: NotificationPermission | "unsupported",
  wanted: string | null,
): DesktopAlerts {
  if (permission === "unsupported") return "unsupported";
  if (permission === "denied") return "blocked";
  return permission === "granted" && wanted === "on" ? "on" : "off";
}

/** "(2) Meeting" while two Corrections are unread; the bare title when none are. */
export function titleWithUnread(title: string, count: number): string {
  const base = withoutUnread(title);
  return count > 0 ? `(${count}) ${base}` : base;
}

export const withoutUnread = (title: string) => title.replace(/^\(\d+\) /, "");
