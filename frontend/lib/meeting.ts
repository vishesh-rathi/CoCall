import type { Meeting, MeetingStatus, Utterance } from "@/lib/api";
import { formatIstDate, IST } from "@/lib/time";

export const PLATFORM_LABELS: Record<Meeting["platform"], string> = {
  google_meet: "Google Meet",
  zoom: "Zoom",
  teams: "Microsoft Teams",
};

export const STATUS_LABELS: Record<MeetingStatus, string> = {
  created: "Created",
  joining: "Joining",
  in_call: "In call",
  ended: "Ended",
  failed: "Couldn't join",
};

/** Statuses the backend may still change, so the frontend keeps re-reading them. */
export function isActive(status: MeetingStatus): boolean {
  return status === "created" || status === "joining" || status === "in_call";
}

export const TIME_ZONE_LABEL = "IST";

/** "1 h 5 min", "12 min", or "Under a minute". */
export function formatDuration(fromIso: string, toIso: string): string {
  const minutes = Math.round((Date.parse(toIso) - Date.parse(fromIso)) / 60_000);
  if (minutes < 1) return "Under a minute";
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
}

/** "Today", "Yesterday", or the IST date, for grouping meetings by the day they were created. */
export function dayLabel(iso: string, now: Date = new Date()): string {
  const daysAgo = Math.round((dayNumber(now) - dayNumber(new Date(iso))) / 86_400_000);
  if (daysAgo === 0) return "Today";
  if (daysAgo === 1) return "Yesterday";
  return formatIstDate(iso);
}

// en-CA writes dates as YYYY-MM-DD, which makes a calendar day in IST easy to compare.
const dayKeyFormat = new Intl.DateTimeFormat("en-CA", { timeZone: IST });
const dayNumber = (date: Date) => Date.parse(dayKeyFormat.format(date));

const languageNames = new Intl.DisplayNames(["en"], { type: "language" });

/** "Hindi" for hi-IN: the language alone, as the region adds nothing for a reader. */
export const languageName = (tag: string) => languageNames.of(tag.split("-")[0]!) ?? tag;

/** The languages spoken in `utterances`, by name, in the order first heard. */
export function languagesHeard(utterances: Utterance[]): string[] {
  // Each tag named once: naming is far dearer than telling tags apart.
  const tags = new Set(utterances.flatMap((u) => u.language ?? []));
  return [...new Set([...tags].map(languageName))];
}

/** Meetings grouped under "Today", "Yesterday" or their date, in the order given. */
export function groupByDay(meetings: Meeting[]): [string, Meeting[]][] {
  const days = new Map<string, Meeting[]>();
  for (const meeting of meetings) {
    const day = dayLabel(meeting.created_at);
    const meetingsThatDay = days.get(day);
    if (meetingsThatDay) meetingsThatDay.push(meeting);
    else days.set(day, [meeting]);
  }
  return [...days];
}
