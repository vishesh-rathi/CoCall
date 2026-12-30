import { describe, expect, it } from "vitest";

import { answerBlocks, sourcesOf } from "@/lib/answer";
import type { AskTurn } from "@/lib/api";

describe("answerBlocks", () => {
  it("keeps lines of a paragraph together and splits paragraphs at blank lines", () => {
    expect(answerBlocks("First line\nsecond line\n\nNext")).toEqual([
      {
        kind: "paragraph",
        lines: [[{ text: "First line", bold: false }], [{ text: "second line", bold: false }]],
      },
      { kind: "paragraph", lines: [[{ text: "Next", bold: false }]] },
    ]);
  });

  it("reads bold runs and lists", () => {
    expect(answerBlocks("Prices:\n- **₹1,200** per seat\n- 10% off\n1. One")).toEqual([
      { kind: "paragraph", lines: [[{ text: "Prices:", bold: false }]] },
      {
        kind: "list",
        ordered: false,
        start: 1,
        items: [
          [
            { text: "₹1,200", bold: true },
            { text: " per seat", bold: false },
          ],
          [{ text: "10% off", bold: false }],
        ],
      },
      { kind: "list", ordered: true, start: 1, items: [[{ text: "One", bold: false }]] },
    ]);
  });

  it("leaves markup as text", () => {
    expect(answerBlocks("<b>hi</b>")).toEqual([
      { kind: "paragraph", lines: [[{ text: "<b>hi</b>", bold: false }]] },
    ]);
  });
});

describe("answerBlocks edge cases", () => {
  const text = (line: string) => [{ text: line, bold: false }];

  it("starts with a list when the answer does", () => {
    expect(answerBlocks("- one\n- two")).toEqual([
      { kind: "list", ordered: false, start: 1, items: [text("one"), text("two")] },
    ]);
  });

  it("reads indented and multi-digit items, and trims the space after the marker", () => {
    expect(answerBlocks("  * a\n• b\n10.  ten\n2) two")).toEqual([
      { kind: "list", ordered: false, start: 1, items: [text("a"), text("b")] },
      { kind: "list", ordered: true, start: 10, items: [text("ten"), text("two")] },
    ]);
  });

  it("starts a new list when bullets follow numbers", () => {
    expect(answerBlocks("1. one\n- dot")).toEqual([
      { kind: "list", ordered: true, start: 1, items: [text("one")] },
      { kind: "list", ordered: false, start: 1, items: [text("dot")] },
    ]);
  });

  it("needs the marker at the start of the line and a space after it", () => {
    expect(answerBlocks("a - b\n-c\nPrice 2. x\n3.x")).toEqual([
      {
        kind: "paragraph",
        lines: [text("a - b"), text("-c"), text("Price 2. x"), text("3.x")],
      },
    ]);
  });

  it("treats a line of spaces as a paragraph break, and reads Windows line ends", () => {
    expect(answerBlocks("one\r\n   \r\ntwo")).toEqual([
      { kind: "paragraph", lines: [text("one")] },
      { kind: "paragraph", lines: [text("two")] },
    ]);
  });

  it("makes whole bold runs bold and leaves the rest as typed", () => {
    expect(answerBlocks("a **b** c __dd__ e")).toEqual([
      {
        kind: "paragraph",
        lines: [
          [
            { text: "a ", bold: false },
            { text: "b", bold: true },
            { text: " c ", bold: false },
            { text: "dd", bold: true },
            { text: " e", bold: false },
          ],
        ],
      },
    ]);
    expect(answerBlocks("**open and _x_ and __ x")).toEqual([
      { kind: "paragraph", lines: [text("**open and _x_ and __ x")] },
    ]);
    expect(answerBlocks("x**b** __a_b__")).toEqual([
      {
        kind: "paragraph",
        lines: [
          [
            { text: "x", bold: false },
            { text: "b", bold: true },
            { text: " __a_b__", bold: false },
          ],
        ],
      },
    ]);
  });

  it("bolds a part only when the whole part is one bold run", () => {
    expect(answerBlocks("**bold** tail")).toEqual([
      {
        kind: "paragraph",
        lines: [
          [
            { text: "bold", bold: true },
            { text: " tail", bold: false },
          ],
        ],
      },
    ]);
    expect(answerBlocks("__a_b__c")).toEqual([{ kind: "paragraph", lines: [text("__a_b__c")] }]);
  });

  it("skips blank lines at the start and end, and splits a list at a blank line", () => {
    expect(answerBlocks("\n  \n\nfirst\n\n\n")).toEqual([
      { kind: "paragraph", lines: [text("first")] },
    ]);
    expect(answerBlocks("- a\n\n- b\nafter")).toEqual([
      { kind: "list", ordered: false, start: 1, items: [text("a")] },
      { kind: "list", ordered: false, start: 1, items: [text("b")] },
      { kind: "paragraph", lines: [text("after")] },
    ]);
  });

  it("is nothing for a blank answer", () => {
    expect(answerBlocks("")).toEqual([]);
    expect(answerBlocks("\n\n")).toEqual([]);
  });
});

describe("sourcesOf", () => {
  const turn = (extra: Partial<AskTurn>): AskTurn => ({
    id: 1,
    question: "Q?",
    answer: "A.",
    found: true,
    from_transcript: null,
    materials: null,
    citations: null,
    web_sources: null,
    asked_at: "2026-11-20T10:00:00Z",
    ...extra,
  });
  const keys = (extra: Partial<AskTurn>) => sourcesOf(turn(extra)).map((source) => source.key);

  it("lists the call, then each Material once, then each web page", () => {
    const citation = { material_id: "m", filename: "b.pdf", location: "page 2", passage: "p" };
    const sources = sourcesOf(
      turn({
        from_transcript: true,
        materials: ["a.pdf", "b.pdf"],
        citations: [citation],
        web_sources: [{ title: "T", url: "https://x.in/p", site: "x.in", published: null }],
      }),
    );
    expect(sources.map((source) => source.key)).toEqual([
      "call",
      "material:a.pdf",
      "material:b.pdf",
      "web:https://x.in/p",
    ]);
    expect(sources[2]).toMatchObject({ filename: "b.pdf", citations: [citation] });
  });

  it("says when nothing held the answer, when it's a general reply, and for answers kept before sources", () => {
    expect(sourcesOf(turn({ found: false, from_transcript: true }))).toEqual([
      { kind: "note", key: "none", label: "Not in the call or Materials", quiet: true },
    ]);
    expect(keys({ from_transcript: false, materials: [] })).toEqual(["chat"]);
    expect(keys({})).toEqual(["found"]);
  });
});
