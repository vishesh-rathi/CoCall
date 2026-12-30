import { describe, expect, it } from "vitest";

import {
  formatIst,
  formatIstDate,
  formatIstDay,
  formatIstMinute,
  formatIstSpan,
  formatIstTime,
} from "@/lib/time";

describe("formatIst", () => {
  it.each([
    ["afternoon", "2026-11-20T10:04:23Z", "20-Nov-2026 03:34:23 PM"],
    ["last second of the day", "2026-11-20T18:29:59Z", "20-Nov-2026 11:59:59 PM"],
    ["midnight", "2026-11-20T18:30:00Z", "21-Nov-2026 12:00:00 AM"],
    ["noon", "2026-11-20T06:30:00Z", "20-Nov-2026 12:00:00 PM"],
    ["new year", "2026-12-31T19:00:00.999Z", "01-Jan-2027 12:30:00 AM"],
    ["september", "2026-09-05T03:00:00Z", "05-Sep-2026 08:30:00 AM"],
    ["an offset other than UTC", "2026-11-20T05:04:23-05:00", "20-Nov-2026 03:34:23 PM"],
  ])("shows %s as %%d-%%b-%%Y %%I:%%M:%%S %%p in IST", (_case, iso, shown) => {
    expect(formatIst(iso)).toBe(shown);
  });
});

describe("formatIstDate", () => {
  it("is the IST day of the time, not the UTC one", () => {
    expect(formatIstDate("2026-11-20T18:30:00Z")).toBe("21-Nov-2026");
    expect(formatIstDate("2026-11-20T18:29:59Z")).toBe("20-Nov-2026");
  });
});

describe("formatIstTime", () => {
  it("is the IST time of day alone, as formatIst writes it", () => {
    expect(formatIstTime("2026-11-20T10:04:23Z")).toBe("03:34:23 PM");
    expect(formatIstTime("2026-11-20T18:30:00Z")).toBe("12:00:00 AM");
  });
});

describe("formatIstDay", () => {
  it("names the IST weekday before the date", () => {
    expect(formatIstDay("2026-12-03T07:26:22Z")).toBe("Thursday, 03-Dec-2026");
    expect(formatIstDay("2026-11-20T18:30:00Z")).toBe("Saturday, 21-Nov-2026");
  });
});

describe("formatIstMinute", () => {
  it("is the date and time to the minute, without a leading zero on the hour", () => {
    expect(formatIstMinute("2026-12-24T08:57:10Z")).toBe("24-Dec-2026, 2:27 PM");
    expect(formatIstMinute("2026-11-20T18:30:00Z")).toBe("21-Nov-2026, 12:00 AM");
    expect(formatIstMinute("2026-11-20T06:30:59Z")).toBe("20-Nov-2026, 12:00 PM");
  });
});

describe("formatIstSpan", () => {
  it("names the day once when both ends fall on it", () => {
    expect(formatIstSpan("2026-12-24T08:57:10Z", "2026-12-24T09:02:55Z")).toEqual([
      "24-Dec-2026, 2:27 PM",
      "2:32 PM",
    ]);
  });

  it("names both days when it runs past midnight in India", () => {
    expect(formatIstSpan("2026-12-24T18:20:00Z", "2026-12-24T18:50:00Z")).toEqual([
      "24-Dec-2026, 11:50 PM",
      "25-Dec-2026, 12:20 AM",
    ]);
  });
});
