import { describe, expect, it } from "vitest";

import { daysLeft } from "@/lib/trash";

describe("daysLeft", () => {
  const now = Date.parse("2026-12-01T10:00:00Z");

  it("counts whole days until the purge", () => {
    expect(daysLeft("2026-12-08T10:00:00Z", now)).toBe("7 days left");
    expect(daysLeft("2026-12-03T09:00:00Z", now)).toBe("1 day left");
  });

  it("says so on the last day, or once the purge is due", () => {
    expect(daysLeft("2026-12-01T22:00:00Z", now)).toBe("Less than a day left");
    expect(daysLeft("2026-11-30T10:00:00Z", now)).toBe("Less than a day left");
  });
});
