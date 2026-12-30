import { describe, expect, it } from "vitest";

import type { MaterialCitation } from "@/lib/api";
import { citationLabel, splitAtQuote } from "@/lib/citations";

const material = (location: string): MaterialCitation => ({
  kind: "material",
  material_id: "m-1",
  filename: "pricing.pdf",
  location,
  passage: "",
  quote: "",
});

describe("citationLabel", () => {
  it("names the Material and where in it, or the site", () => {
    expect(citationLabel(material("page 3"))).toBe("pricing.pdf · page 3");
    expect(citationLabel(material(""))).toBe("pricing.pdf");
    expect(
      citationLabel({
        kind: "web",
        url: "https://rbi.org.in/x",
        domain: "rbi.org.in",
        title: "Policy",
        quote: "",
        published: null,
        trust_reason: "",
      }),
    ).toBe("rbi.org.in");
  });
});

describe("splitAtQuote", () => {
  it("finds the quote whatever its case and spacing", () => {
    const passage = "Plans: Annual  plans get\n10% off. Monthly…";
    expect(splitAtQuote(passage, "annual plans get 10% off")).toEqual({
      before: "Plans: ",
      quote: "Annual  plans get\n10% off",
      after: ". Monthly…",
    });
  });

  it("is null when the passage doesn't hold the quote", () => {
    expect(splitAtQuote("Per seat: ₹1,200", "₹1,500 (a seat)")).toBeNull();
    expect(splitAtQuote("Per seat", "  ")).toBeNull();
  });
});
