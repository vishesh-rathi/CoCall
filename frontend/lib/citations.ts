import type { MaterialCitation, WebCitation } from "@/lib/api";

/** "pricing.pdf · page 3", or the site for a web page. */
export function citationLabel(citation: MaterialCitation | WebCitation): string {
  if (citation.kind === "web") return citation.domain;
  return citation.location ? `${citation.filename} · ${citation.location}` : citation.filename;
}

/**
 * The passage split around the quote, found whatever its case and spacing, or null when the
 * passage doesn't hold it.
 */
export function splitAtQuote(
  passage: string,
  quote: string,
): { before: string; quote: string; after: string } | null {
  const words = quote.trim().split(/\s+/).filter(Boolean).map(escapeRegExp);
  if (words.length === 0) return null;
  const found = new RegExp(words.join("\\s+"), "i").exec(passage);
  if (!found) return null;
  return {
    before: passage.slice(0, found.index),
    quote: found[0],
    after: passage.slice(found.index + found[0].length),
  };
}

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
