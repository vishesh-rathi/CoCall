import { describe, expect, it } from "vitest";

import { callLinkIn, typedCallLink } from "@/lib/meetingLink";

describe("callLinkIn", () => {
  it.each([
    ["https://meet.google.com/abc-defg-hij", "https://meet.google.com/abc-defg-hij"],
    ["Join: meet.google.com/abc-defg-hij.", "https://meet.google.com/abc-defg-hij"],
    ["(https://acme.zoom.us/j/1?pwd=x.1)", "https://acme.zoom.us/j/1?pwd=x.1"],
    ["Teams <https://teams.live.com/meet/9?p=a> now", "https://teams.live.com/meet/9?p=a"],
  ])("finds the link in %j", (text, link) => expect(callLinkIn(text)).toBe(link));

  it.each(["", "See you at 5", "https://example.com/zoom", "https://notzoom.us/j/1"])(
    "finds none in %j",
    (text) => expect(callLinkIn(text)).toBeNull(),
  );
});

it("sends anything else as typed, as a link, for the backend to refuse", () => {
  expect(typedCallLink(" example.com/x ")).toBe("https://example.com/x");
  expect(typedCallLink("http://example.com/x")).toBe("http://example.com/x");
});
