import { describe, expect, it } from "vitest";

import type { Utterance, Verdict } from "@/lib/api";
import {
  announcements,
  desktopAlerts,
  readIds,
  titleWithUnread,
  waitingAlert,
  withoutRead,
  withoutUnread,
  withRead,
} from "@/lib/corrections";

const correction = (id: number, utteranceId = id, extra: Partial<Verdict> = {}): Verdict => ({
  id,
  utterance_id: utteranceId,
  claim: `claim ${id}`,
  outcome: "contradicted",
  correction: `correction ${id}`,
  findings: [],
  ...extra,
});

const said = (id: number, speaker: string): Utterance => ({
  id,
  speaker,
  speaker_key: speaker,
  started_at: "2026-11-20T10:00:00Z",
  ended_at: "2026-11-20T10:00:01Z",
  text: "",
  code_mixed_text: "",
  language: null,
  by_agent: false,
});

describe("read Corrections", () => {
  it("reads the ids kept in this browser", () => {
    expect([...readIds("[1,2,3]")]).toEqual([1, 2, 3]);
  });

  it("counts anything unreadable as none read", () => {
    for (const stored of [null, "", "not json", "{}", '"1"', "42", "null"]) {
      expect(readIds(stored).size, String(stored)).toBe(0);
    }
  });

  it("skips entries that aren't ids", () => {
    expect([...readIds('[1,"2",null,3.5,{"id":4}]')]).toEqual([1, 3.5]);
  });

  it("adds newly read ids once each, keeping the ones before", () => {
    expect(withRead(null, [3])).toBe("[3]");
    expect(withRead("[1,2]", [2, 3, 3])).toBe("[1,2,3]");
    expect(withRead("garbage", [])).toBe("[]");
  });
});

it("makes a read Correction unread again", () => {
  expect(withoutRead("[1,2,3]", [2, 9])).toBe("[1,3]");
  expect(withoutRead(null, [2])).toBe("[]");
});

describe("announcements", () => {
  const none = new Set<number>();
  const announcedBefore = (...ids: number[]) =>
    new Map(ids.map((id) => [id, correction(id).correction]));

  it("announces nothing until what was stored before the page opened is in", () => {
    const result = announcements({
      announced: null,
      corrections: [correction(1)],
      read: none,
      utterances: [],
      ready: false,
    });
    expect(result).toEqual({ announced: null, news: [] });
  });

  it("sums up the unread Corrections already there in one announcement", () => {
    const result = announcements({
      announced: null,
      corrections: [correction(1), correction(2), correction(3)],
      read: new Set([2]),
      utterances: [],
      ready: true,
    });
    expect(result.news).toEqual([{ kind: "waiting", waiting: [correction(1), correction(3)] }]);
    expect([...result.announced!.keys()]).toEqual([1, 2, 3]);
  });

  it("says nothing at first when everything there is read, or nothing is", () => {
    const allRead = announcements({
      announced: null,
      corrections: [correction(1)],
      read: new Set([1]),
      utterances: [],
      ready: true,
    });
    expect(allRead.news).toEqual([]);
    expect([...allRead.announced!.keys()]).toEqual([1]);

    const empty = announcements({
      announced: null,
      corrections: [],
      read: none,
      utterances: [],
      ready: true,
    });
    expect(empty).toEqual({ announced: new Map(), news: [] });
  });

  it("then announces each new Correction on its own, with who said it, read or not", () => {
    const result = announcements({
      announced: announcedBefore(1),
      corrections: [correction(1), correction(2, 20), correction(3, 30)],
      read: new Set([3]),
      utterances: [said(20, "Asha")],
      ready: true,
    });
    expect(result.news).toEqual([
      { kind: "arrived", correction: correction(2, 20), speaker: "Asha" },
      { kind: "arrived", correction: correction(3, 30), speaker: undefined },
    ]);
    expect([...result.announced!.keys()].sort()).toEqual([1, 2, 3]);
  });

  it("announces each Correction only once", () => {
    const first = announcements({
      announced: announcedBefore(),
      corrections: [correction(1)],
      read: none,
      utterances: [],
      ready: true,
    });
    const again = announcements({
      announced: first.announced,
      corrections: [correction(1)],
      read: none,
      utterances: [],
      ready: true,
    });
    expect(first.news).toHaveLength(1);
    expect(again.news).toEqual([]);
  });

  it("announces a Correction again once it says something else", () => {
    const changed = correction(1, 1, { correction: "12%, not 20%" });
    const result = announcements({
      announced: announcedBefore(1),
      corrections: [changed],
      read: new Set([1]),
      utterances: [],
      ready: true,
    });
    expect(result.news).toEqual([{ kind: "arrived", correction: changed, speaker: undefined }]);
  });

  it("remembers what it announced even once a Correction is no longer shown", () => {
    const result = announcements({
      announced: announcedBefore(1, 2),
      corrections: [correction(2)],
      read: none,
      utterances: [],
      ready: true,
    });
    expect([...result.announced!.keys()].sort()).toEqual([1, 2]);
  });

  it("leaves the map it was given alone", () => {
    const announced = announcedBefore(1);
    announcements({
      announced,
      corrections: [correction(1), correction(2)],
      read: none,
      utterances: [],
      ready: true,
    });
    expect([...announced.keys()]).toEqual([1]);
  });
});

describe("waitingAlert", () => {
  it("shows a single waiting Correction in full", () => {
    expect(waitingAlert([correction(4)])).toEqual({
      title: "A Correction you haven't seen",
      correction: "correction 4",
      showLabel: "Show in Transcript",
      newest: correction(4),
    });
  });

  it("counts several and shows the latest", () => {
    expect(waitingAlert([correction(1), correction(2), correction(3)])).toEqual({
      title: "3 Corrections you haven't seen",
      correction: null,
      showLabel: "Show the latest",
      newest: correction(3),
    });
  });
});

describe("desktopAlerts", () => {
  it("is on only when wanted and allowed", () => {
    expect(desktopAlerts("granted", "on")).toBe("on");
    expect(desktopAlerts("granted", "off")).toBe("off");
    expect(desktopAlerts("granted", null)).toBe("off");
    expect(desktopAlerts("default", "on")).toBe("off");
  });

  it("says when the browser blocks them or can't show them", () => {
    expect(desktopAlerts("denied", "on")).toBe("blocked");
    expect(desktopAlerts("unsupported", "on")).toBe("unsupported");
  });
});

describe("unread count in the title", () => {
  it("puts the count before the title, replacing any count there", () => {
    expect(titleWithUnread("Meeting · CoCall", 2)).toBe("(2) Meeting · CoCall");
    expect(titleWithUnread("(2) Meeting · CoCall", 12)).toBe("(12) Meeting · CoCall");
  });

  it("takes the count away when nothing is unread", () => {
    expect(titleWithUnread("(3) Meeting · CoCall", 0)).toBe("Meeting · CoCall");
    expect(titleWithUnread("Meeting · CoCall", 0)).toBe("Meeting · CoCall");
    expect(withoutUnread("(3) Meeting · CoCall")).toBe("Meeting · CoCall");
    expect(withoutUnread("(12) Meeting · CoCall")).toBe("Meeting · CoCall");
  });

  it("leaves a title that only looks like a count alone", () => {
    expect(withoutUnread("(new) Meeting")).toBe("(new) Meeting");
    expect(withoutUnread("Meeting (3) ")).toBe("Meeting (3) ");
    expect(withoutUnread("(3)Meeting")).toBe("(3)Meeting");
  });
});
