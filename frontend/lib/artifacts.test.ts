import { describe, expect, it } from "vitest";

import type { Artifact } from "@/lib/api";
import {
  type ArtifactDraft,
  artifactRequest,
  draftProblem,
  artifactName,
  columnProblems,
  figuresToCheck,
  inProgress,
  lengthsFor,
  newer,
  outlineFileProblem,
  withLive,
  withOption,
} from "@/lib/artifacts";

type Status = Artifact["versions"][number]["status"];

function anArtifact(id: string, created: string, ...statuses: Status[]): Artifact {
  return {
    id,
    kind: "document",
    request: `Request ${id}`,
    length: "standard",
    sources: ["transcript"],
    columns: [],
    outline: null,
    theme: null,
    requested_by: "Asha",
    created_at: created,
    versions: statuses.map((status, index) => ({
      number: statuses.length - index,
      status,
      title: status === "ready" ? `Title ${id}` : null,
      failure: null,
      unsupported_figures: 0,
      created_at: created,
      finished_at: null,
      change: null,
      drew_on_removed_material: false,
    })),
    revisable: false,
    purge_at: null,
  };
}

describe("newer", () => {
  it("prefers more Versions, then the latest further along", () => {
    const queued = anArtifact("a", "2026-12-14T10:00:00Z", "queued");
    const writing = anArtifact("a", "2026-12-14T10:00:00Z", "writing");
    const ready = anArtifact("a", "2026-12-14T10:00:00Z", "ready");
    const revising = anArtifact("a", "2026-12-14T10:00:00Z", "queued", "ready");

    expect(newer(queued, writing)).toBe(writing);
    expect(newer(ready, writing)).toBe(ready);
    expect(newer(ready, revising)).toBe(revising);
    expect(newer(revising, ready)).toBe(revising);
  });
});

describe("withLive", () => {
  const early = anArtifact("a", "2026-12-14T10:00:00Z", "ready");
  const late = anArtifact("b", "2026-12-14T11:00:00Z", "queued");

  it("adds pushes not listed yet, newest first, and keeps the newer copy of each", () => {
    const merged = withLive(
      [early],
      { b: late, a: anArtifact("a", "2026-12-14T10:00:00Z", "writing") },
      new Set(),
    );

    expect(merged.map((a) => [a.id, a.versions[0]!.status])).toEqual([
      ["b", "queued"],
      ["a", "ready"],
    ]);
  });

  it("leaves out a push for one moved to the Trash here", () => {
    expect(withLive([], { a: early }, new Set(["a"]))).toEqual([]);
  });
});

describe("small helpers", () => {
  it("names, counts and tells what's in progress", () => {
    expect(figuresToCheck(0)).toBeNull();
    expect(figuresToCheck(1)).toBe("1 figure to check");
    expect(figuresToCheck(3)).toBe("3 figures to check");
    expect(artifactName(anArtifact("a", "2026-12-14T10:00:00Z", "queued", "ready"))).toBe(
      "Title a",
    );
    expect(artifactName(anArtifact("a", "2026-12-14T10:00:00Z", "failed"))).toBe("Request a");
    expect(inProgress(anArtifact("a", "2026-12-14T10:00:00Z", "writing", "ready"))).toBe(true);
    expect(inProgress(anArtifact("a", "2026-12-14T10:00:00Z", "failed", "ready"))).toBe(false);
  });
});

describe("columnProblems", () => {
  const plan = { name: "Plan", type: "text" as const, description: "The plan", options: [] };

  it("passes a named, described column", () => {
    expect(columnProblems(plan, [])).toEqual({});
  });

  it("refuses brackets in a name, and another column's name", () => {
    expect(columnProblems({ ...plan, name: "Plan [a]" }, []).name).toMatch(/brackets/);
    expect(columnProblems({ ...plan, name: "plan" }, [plan]).name).toMatch(/already has this name/);
  });

  it("names every field that stops a column being saved", () => {
    const blank = { name: "", type: "enum" as const, description: " ", options: ["One"] };

    expect(columnProblems(blank, [])).toEqual({
      name: "Give the column a name.",
      options: "Add at least two options.",
      description: "Describe what the column holds.",
    });
    expect(
      columnProblems({ ...blank, name: "Stage", description: "x", options: ["A", "B"] }, []),
    ).toEqual({});
  });
});

describe("withOption", () => {
  it("adds a new option, trimmed, but never a blank or a repeat", () => {
    expect(withOption(["Small"], " Large ")).toEqual(["Small", "Large"]);
    expect(withOption(["Small"], "small")).toEqual(["Small"]);
    expect(withOption(["Small"], "  ")).toEqual(["Small"]);
  });
});

describe("lengthsFor", () => {
  it("counts a document's length in pages and a deck's in slides", () => {
    expect(lengthsFor("document").map((l) => l.ceiling)).toEqual([
      "Up to 1 page",
      "Up to 3 pages",
      "Up to 6 pages",
    ]);
    expect(lengthsFor("deck").map((l) => l.ceiling)).toEqual([
      "Up to 6 slides",
      "Up to 12 slides",
      "Up to 20 slides",
    ]);
  });
});

describe("outlineFileProblem", () => {
  it("lets through the kinds of file an Outline may be", () => {
    for (const name of ["plan.docx", "plan.PDF", "plan.pptx", "plan.md", "plan.txt"]) {
      expect(outlineFileProblem(new File(["1. Today"], name))).toBeNull();
    }
  });

  it("refuses another kind, an empty file and one past 5 MB, saying why", () => {
    expect(outlineFileProblem(new File(["a"], "plan.xlsx"))).toMatch(/as an Outline/);
    expect(outlineFileProblem(new File([], "plan.md"))).toMatch(/is empty/);
    const large = new File([new Uint8Array(5 * 1024 * 1024 + 1)], "plan.md");
    expect(outlineFileProblem(large)).toMatch(/too large for an Outline/);
  });
});

describe("a New Artifact's form", () => {
  const draft: ArtifactDraft = {
    kind: "document",
    request: "  A recap ",
    sources: new Set(["internal", "transcript"]),
    columns: [],
    outline: null,
    theme: "nord",
    length: "short",
  };
  const plan = { name: "Plan", type: "text" as const, description: "The plan", options: [] };
  const outline = { filename: "o.md", text: "# One" };

  it("says what's missing, in the order asked", () => {
    expect(draftProblem({ ...draft, request: "  " })).toBe("Say what it should be.");
    expect(draftProblem({ ...draft, kind: "spreadsheet" })).toBe("Add at least one column.");
    expect(draftProblem({ ...draft, sources: new Set() })).toBe("Tick at least one thing to use.");
    expect(draftProblem(draft)).toBeNull();
  });

  it("sends only what its kind takes, the sources in a fixed order", () => {
    const shared = { request: "A recap", sources: ["transcript", "internal"] };
    expect(artifactRequest(draft)).toEqual({ ...shared, kind: "document", length: "short" });
    expect(artifactRequest({ ...draft, kind: "spreadsheet", columns: [plan] })).toEqual({
      ...shared,
      kind: "spreadsheet",
      columns: [plan],
    });
    expect(artifactRequest({ ...draft, kind: "deck" })).toEqual({
      ...shared,
      kind: "deck",
      length: "short",
      theme: "nord",
    });
    expect(artifactRequest({ ...draft, kind: "deck", outline })).toEqual({
      ...shared,
      kind: "deck",
      outline,
      theme: "nord",
    });
  });
});
