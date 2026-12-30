import { afterEach, describe, expect, it, vi } from "vitest";

import type { Utterance, Verdict } from "@/lib/api";
import {
  groupTurns,
  jumpToUtterance,
  keepUnchanged,
  mergeUtterances,
  mergeVerdicts,
  shownCorrections,
  utteranceAnchor,
  verdictsByUtterance,
} from "@/lib/transcript";

const utterance = (id: number, startedAt: string, extra: Partial<Utterance> = {}): Utterance => ({
  id,
  speaker: "Asha",
  speaker_key: "1",
  started_at: startedAt,
  ended_at: startedAt,
  text: `line ${id}`,
  code_mixed_text: `line ${id}`,
  language: "en-IN",
  by_agent: false,
  ...extra,
});

const verdict = (id: number, utteranceId: number, extra: Partial<Verdict> = {}): Verdict => ({
  id,
  utterance_id: utteranceId,
  claim: `claim ${id}`,
  outcome: "contradicted",
  correction: `correction ${id}`,
  findings: [],
  ...extra,
});

const ids = (items: { id: number }[]) => items.map((item) => item.id);

describe("mergeUtterances", () => {
  const a = utterance(1, "2026-11-20T10:00:00Z");
  const b = utterance(2, "2026-11-20T10:00:05Z");
  const c = utterance(3, "2026-11-20T10:00:10Z");

  it("appends Utterances that come after the last one", () => {
    expect(ids(mergeUtterances([], [a]))).toEqual([1]);
    expect(ids(mergeUtterances([a], [b, c]))).toEqual([1, 2, 3]);
  });

  it("is idempotent: merging what's already there changes nothing", () => {
    const once = mergeUtterances([a, b], [b, c]);
    expect(ids(once)).toEqual([1, 2, 3]);
    expect(mergeUtterances(once, once)).toEqual(once);
    expect(mergeUtterances(once, [])).toEqual(once);
  });

  it("puts Utterances arriving out of order in Transcript order", () => {
    expect(ids(mergeUtterances([c], [a]))).toEqual([1, 3]);
    expect(ids(mergeUtterances([a, c], [b]))).toEqual([1, 2, 3]);
    expect(ids(mergeUtterances([], [c, a, b]))).toEqual([1, 2, 3]);
  });

  it("orders by start time, not by id", () => {
    const early = utterance(9, "2026-11-20T09:59:00Z");
    expect(ids(mergeUtterances([a, b], [early]))).toEqual([9, 1, 2]);
  });

  it("compares times as instants, whatever their written form", () => {
    // Pydantic writes no fraction for a whole second: "…:23Z" is earlier than "…:23.5Z".
    const whole = utterance(2, "2026-11-20T10:00:23Z");
    const half = utterance(1, "2026-11-20T10:00:23.500000Z");
    const offset = utterance(3, "2026-11-20T15:30:23.250+05:30");
    expect(ids(mergeUtterances([half], [whole]))).toEqual([2, 1]);
    expect(ids(mergeUtterances([], [half, offset, whole]))).toEqual([2, 3, 1]);
  });

  it("breaks a tie in start time by id", () => {
    const first = utterance(4, "2026-11-20T10:00:00Z");
    const second = utterance(5, "2026-11-20T10:00:00Z");
    expect(ids(mergeUtterances([second], [first]))).toEqual([4, 5]);
    expect(ids(mergeUtterances([first], [second]))).toEqual([4, 5]);
  });

  it("orders Utterances that share a start time by id, whatever order they arrive in", () => {
    const at = "2026-11-20T10:00:00Z";
    const [x, y, z] = [utterance(7, at), utterance(8, at), utterance(9, at)];
    expect(ids(mergeUtterances([z], [y]))).toEqual([8, 9]);
    expect(ids(mergeUtterances([x, z], [y]))).toEqual([7, 8, 9]);
    expect(ids(mergeUtterances([], [z, x, y]))).toEqual([7, 8, 9]);
    expect(ids(mergeUtterances([y], [x, z]))).toEqual([7, 8, 9]);
  });

  it("keeps the latest copy of an Utterance sent again", () => {
    const revised = { ...b, text: "revised" };
    const merged = mergeUtterances([a, b, c], [revised]);
    expect(ids(merged)).toEqual([1, 2, 3]);
    expect(merged[1]!.text).toBe("revised");
  });

  it("keeps the later of two copies within one batch, once", () => {
    const merged = mergeUtterances([a], [b, { ...b, text: "again" }]);
    expect(ids(merged)).toEqual([1, 2]);
    expect(merged[1]!.text).toBe("again");
  });

  it("re-sorts when the copy sent again has moved", () => {
    const moved = { ...a, started_at: "2026-11-20T10:00:07Z" };
    expect(ids(mergeUtterances([a, b, c], [moved]))).toEqual([2, 1, 3]);
  });

  it("moves a copy sent again to the end without keeping the old one", () => {
    const latest = { ...a, started_at: "2026-11-20T10:00:20Z" };
    expect(ids(mergeUtterances([a, b, c], [latest]))).toEqual([2, 3, 1]);
  });

  it("leaves its inputs alone", () => {
    const current = [a, c];
    const incoming = [b];
    mergeUtterances(current, incoming);
    expect(ids(current)).toEqual([1, 3]);
    expect(ids(incoming)).toEqual([2]);
  });
});

describe("mergeVerdicts", () => {
  it("keeps each Verdict once, oldest (lowest id) first", () => {
    const merged = mergeVerdicts([verdict(3, 1)], [verdict(1, 2), verdict(3, 1), verdict(2, 9)]);
    expect(ids(merged)).toEqual([1, 2, 3]);
    expect(mergeVerdicts(merged, merged)).toEqual(merged);
  });

  it("appends a new Verdict and replaces a changed one", () => {
    expect(ids(mergeVerdicts([verdict(1, 1)], [verdict(2, 1)]))).toEqual([1, 2]);
    const merged = mergeVerdicts([verdict(1, 1)], [verdict(1, 1, { claim: "revised" })]);
    expect(merged).toHaveLength(1);
    expect(merged[0]!.claim).toBe("revised");
  });
});

describe("verdictsByUtterance", () => {
  it("lists each Utterance's Verdicts in the order given", () => {
    const byUtterance = verdictsByUtterance([verdict(1, 10), verdict(2, 20), verdict(3, 10)]);
    expect([...byUtterance.keys()]).toEqual([10, 20]);
    expect(ids(byUtterance.get(10)!)).toEqual([1, 3]);
    expect(ids(byUtterance.get(20)!)).toEqual([2]);
    expect(byUtterance.get(30)).toBeUndefined();
  });

  it("is empty without Verdicts", () => {
    expect(verdictsByUtterance([]).size).toBe(0);
  });
});

describe("shownCorrections", () => {
  const said = [
    utterance(1, "2026-11-20T10:00:00Z"),
    utterance(2, "2026-11-20T10:00:05Z"),
    utterance(3, "2026-11-20T10:00:10Z"),
  ];

  it("shows only Contradicted Verdicts, never Conflicting Sources", () => {
    const shown = shownCorrections(
      [
        verdict(1, 1),
        verdict(2, 2, { outcome: "supported" }),
        verdict(3, 3, { outcome: "conflicting", correction: null }),
      ],
      said,
    );
    expect(ids(shown)).toEqual([1]);
  });

  it("holds back a Verdict that arrived before its Utterance until the Utterance is in", () => {
    const early = verdict(1, 4);
    expect(shownCorrections([early], said)).toEqual([]);
    expect(ids(shownCorrections([early], [...said, utterance(4, "2026-11-20T10:00:15Z")]))).toEqual(
      [1],
    );
  });

  it("orders Corrections as said, then by id within one Utterance", () => {
    const shown = shownCorrections(
      [verdict(5, 3), verdict(7, 1), verdict(6, 1), verdict(4, 2)],
      said,
    );
    expect(ids(shown)).toEqual([6, 7, 4, 5]);
  });

  it("follows the Transcript's order, not the Utterances' ids", () => {
    const reordered = [said[2]!, said[0]!, said[1]!];
    expect(ids(shownCorrections([verdict(1, 1), verdict(2, 3)], reordered))).toEqual([2, 1]);
  });
});

describe("groupTurns", () => {
  it("groups consecutive Utterances by speaker", () => {
    const by = (id: number, speaker: string) => utterance(id, "", { speaker });
    const turns = groupTurns([by(1, "A"), by(2, "A"), by(3, "B"), by(4, "A")]);
    expect(turns.map(ids)).toEqual([[1, 2], [3], [4]]);
  });

  it("keeps participants with the same display name in separate turns", () => {
    const first = utterance(1, "", { speaker_key: "1" });
    const second = utterance(2, "", { speaker_key: "2" });
    expect(groupTurns([first, second]).map(ids)).toEqual([[1], [2]]);
  });

  it("keeps the Agent's answers apart from a participant who shares its name", () => {
    const person = utterance(1, "", { speaker: "CoCall" });
    const agent = utterance(2, "", { speaker: "CoCall", by_agent: true });
    expect(groupTurns([person, agent]).map(ids)).toEqual([[1], [2]]);
  });

  it("has no turns without Utterances", () => {
    expect(groupTurns([])).toEqual([]);
  });
});

describe("jumpToUtterance", () => {
  afterEach(() => {
    vi.useRealTimers();
    document.body.replaceChildren();
  });

  function row(utteranceId: number) {
    const element = document.createElement("li");
    element.id = utteranceAnchor(utteranceId);
    element.tabIndex = -1;
    element.scrollIntoView = vi.fn();
    document.body.append(element);
    return element;
  }

  it("scrolls the line into the middle, focuses it and outlines it", () => {
    const line = row(7);
    jumpToUtterance(7);
    expect(line.scrollIntoView).toHaveBeenCalledWith({
      behavior: "smooth",
      block: "center",
    });
    expect(document.activeElement).toBe(line);
    expect(line.dataset.located).toBe("");
  });

  it("drops the outline once focus leaves the line", () => {
    const line = row(7);
    jumpToUtterance(7);
    line.dispatchEvent(new FocusEvent("blur"));
    expect(line.dataset.located).toBeUndefined();
    line.dataset.located = "";
    line.dispatchEvent(new FocusEvent("blur"));
    expect(line.dataset.located).toBe("");
  });

  it("drops the outline after a moment", () => {
    vi.useFakeTimers();
    const line = row(7);
    jumpToUtterance(7);
    vi.advanceTimersByTime(2599);
    expect(line.dataset.located).toBe("");
    vi.advanceTimersByTime(1);
    expect(line.dataset.located).toBeUndefined();
  });

  it("does nothing for a line not on the page", () => {
    expect(() => jumpToUtterance(404)).not.toThrow();
  });
});

describe("merging what's already there", () => {
  const said = utterance(1, "2026-11-20T10:00:00Z");

  it("hands back the same list for an identical copy, so nothing is drawn again", () => {
    const current = [said];
    expect(mergeUtterances(current, [{ ...said }])).toBe(current);
  });

  it("shows a changed code-mixed text, keeping the other lines as they were", () => {
    const other = utterance(2, "2026-11-20T10:00:05Z");
    const current = [said, other];
    const merged = mergeUtterances(current, [{ ...said, code_mixed_text: "naya" }, { ...other }]);
    expect(merged[0]!.code_mixed_text).toBe("naya");
    expect(merged[1]).toBe(other);
  });

  it("keeps the objects a re-read snapshot didn't change, and drops what it withdrew", () => {
    const [first, second] = [verdict(1, 1), verdict(2, 1)];
    const current = [first, second];
    expect(keepUnchanged(current, [{ ...first }, { ...second }])).toBe(current);

    const withdrawn = keepUnchanged(current, [{ ...first }]);
    expect(withdrawn).toEqual([first]);
    expect(withdrawn[0]).toBe(first);

    const changed = keepUnchanged(current, [{ ...first }, { ...second, correction: "new" }]);
    expect(changed[0]).toBe(first);
    expect(changed[1]!.correction).toBe("new");
  });
});
