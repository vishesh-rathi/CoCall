// Every time a person reads is in India Standard Time, wherever they are: to the second in the
// record (`formatIst`, as the backend's exports and answers write it, backend/app/core/ist.py), to
// the minute for when a meeting was (`formatIstMinute`, `formatIstSpan`).

export const IST = "Asia/Kolkata";

const parts = new Intl.DateTimeFormat("en-US", {
  timeZone: IST,
  weekday: "long",
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: true,
});

function istParts(iso: string): Record<Intl.DateTimeFormatPartTypes, string> {
  const found = {} as Record<Intl.DateTimeFormatPartTypes, string>;
  for (const { type, value } of parts.formatToParts(new Date(iso))) found[type] = value;
  return found;
}

/** "20-Nov-2026 03:34:23 PM": `%d-%b-%Y %I:%M:%S %p` in IST. */
export function formatIst(iso: string): string {
  const p = istParts(iso);
  return `${p.day}-${p.month}-${p.year} ${p.hour}:${p.minute}:${p.second} ${p.dayPeriod}`;
}

/** "20-Nov-2026": the IST day alone, as in `formatIst`. */
export function formatIstDate(iso: string): string {
  const p = istParts(iso);
  return `${p.day}-${p.month}-${p.year}`;
}

/** "03:34:23 PM": the time of day alone, as in `formatIst`. */
export function formatIstTime(iso: string): string {
  const p = istParts(iso);
  return `${p.hour}:${p.minute}:${p.second} ${p.dayPeriod}`;
}

function istMinute(iso: string): string {
  const p = istParts(iso);
  return `${Number(p.hour)}:${p.minute} ${p.dayPeriod}`;
}

/** "24-Dec-2026, 2:27 PM": when a meeting was, where seconds would only be noise. */
export function formatIstMinute(iso: string): string {
  return `${formatIstDate(iso)}, ${istMinute(iso)}`;
}

/** Both ends of a meeting, the day named again only if it ended on another:
 * "24-Dec-2026, 2:27 PM" and "2:32 PM". */
export function formatIstSpan(fromIso: string, toIso: string): [string, string] {
  const to = sameIstDay(fromIso, toIso) ? istMinute(toIso) : formatIstMinute(toIso);
  return [formatIstMinute(fromIso), to];
}

/** India has no daylight saving, so its days are plain arithmetic: far cheaper than formatting. */
const IST_OFFSET_MS = 5.5 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

/** Whether both are on the same IST day. */
export const sameIstDay = (a: string, b: string): boolean => istDay(a) === istDay(b);

const istDay = (iso: string) => Math.floor((Date.parse(iso) + IST_OFFSET_MS) / DAY_MS);

/** "Friday, 20-Nov-2026": the IST day with its weekday, for a heading over that day's lines. */
export function formatIstDay(iso: string): string {
  const p = istParts(iso);
  return `${p.weekday}, ${p.day}-${p.month}-${p.year}`;
}
