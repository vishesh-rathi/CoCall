import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Meeting } from "@/lib/api";
import { dayLabel, formatDuration, groupByDay, isActive, languageName } from "@/lib/meeting";

describe("dayLabel", () => {
  const now = new Date("2026-11-21T05:00:00Z"); // 10:30 AM on the 21st in India

  it("calls the IST calendar day, not the UTC one", () => {
    // 20:00 UTC on the 20th is already the 21st in India.
    expect(dayLabel("2026-11-20T20:00:00Z", now)).toBe("Today");
    expect(dayLabel("2026-11-20T18:29:59Z", now)).toBe("Yesterday");
    expect(dayLabel("2026-11-20T18:30:00Z", now)).toBe("Today");
    expect(dayLabel("2026-11-19T18:29:59Z", now)).toBe("19-Nov-2026");
  });

  it("names older days by their IST date", () => {
    expect(dayLabel("2026-11-19T06:00:00Z", now)).toBe("19-Nov-2026");
    expect(dayLabel("2026-01-01T00:00:00Z", now)).toBe("01-Jan-2026");
    expect(dayLabel("2025-12-31T12:00:00Z", now)).toBe("31-Dec-2025");
  });

  it("counts across a year's end by IST midnight", () => {
    const newYear = new Date("2026-12-31T19:00:00Z"); // 12:30 AM on 1 January 2027 in India
    expect(dayLabel("2026-12-31T18:45:00Z", newYear)).toBe("Today");
    expect(dayLabel("2026-12-31T10:00:00Z", newYear)).toBe("Yesterday");
    expect(dayLabel("2026-12-30T10:00:00Z", newYear)).toBe("30-Dec-2026");
  });

  it("treats a day yet to come as a date", () => {
    expect(dayLabel("2026-11-22T06:00:00Z", now)).toBe("22-Nov-2026");
  });
});

describe("formatDuration", () => {
  const at = (seconds: number) =>
    new Date(Date.UTC(2026, 10, 20, 10) + seconds * 1000).toISOString();
  const start = at(0);

  it("says under a minute for less than half a minute", () => {
    expect(formatDuration(start, start)).toBe("Under a minute");
    expect(formatDuration(start, at(29))).toBe("Under a minute");
    expect(formatDuration(start, at(-90))).toBe("Under a minute");
  });

  it("rounds to the nearest minute", () => {
    expect(formatDuration(start, at(30))).toBe("1 min");
    expect(formatDuration(start, at(59.5))).toBe("1 min");
    expect(formatDuration(start, at(60))).toBe("1 min");
    expect(formatDuration(start, at(89))).toBe("1 min");
    expect(formatDuration(start, at(90))).toBe("2 min");
    expect(formatDuration(start, at(59 * 60))).toBe("59 min");
  });

  it("counts hours past the hour", () => {
    expect(formatDuration(start, at(59 * 60 + 30))).toBe("1 h 0 min");
    expect(formatDuration(start, at(60 * 60))).toBe("1 h 0 min");
    expect(formatDuration(start, at(65 * 60))).toBe("1 h 5 min");
    expect(formatDuration(start, at(25 * 60 * 60 + 60))).toBe("25 h 1 min");
  });
});

describe("groupByDay", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-21T05:00:00Z"));
  });
  afterEach(() => vi.useRealTimers());

  const meeting = (id: string, createdAt: string) => ({ id, created_at: createdAt }) as Meeting;

  it("groups meetings under their day, keeping the order given", () => {
    const groups = groupByDay([
      meeting("a", "2026-11-21T04:00:00Z"),
      meeting("b", "2026-11-20T10:00:00Z"),
      meeting("c", "2026-11-21T01:00:00Z"),
      meeting("d", "2026-11-19T10:00:00Z"),
    ]);
    expect(groups.map(([day, meetings]) => [day, meetings.map((m) => m.id)])).toEqual([
      ["Today", ["a", "c"]],
      ["Yesterday", ["b"]],
      ["19-Nov-2026", ["d"]],
    ]);
  });

  it("has no groups without meetings", () => {
    expect(groupByDay([])).toEqual([]);
  });
});

describe("isActive", () => {
  it("is true only while the backend may still change the status", () => {
    expect(isActive("created")).toBe(true);
    expect(isActive("joining")).toBe(true);
    expect(isActive("in_call")).toBe(true);
    expect(isActive("ended")).toBe(false);
    expect(isActive("failed")).toBe(false);
  });
});

describe("languageName", () => {
  it("names the language without its region", () => {
    expect(languageName("hi-IN")).toBe("Hindi");
    expect(languageName("en")).toBe("English");
  });
});
