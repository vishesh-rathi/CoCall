// Deck Themes: the look a Deck is laid out in, a Preset or one's own upload (ADR 0022).

import type { DeckTheme, DeckThemes } from "@/lib/api";
import { pickedFileProblem } from "@/lib/files";

/** The Preset a Deck is laid out in when none is chosen. */
export const DEFAULT_THEME = "boardroom";

/** Where this browser remembers the Theme last chosen, so the next Deck starts in it. */
export const THEME_STORAGE_KEY = "cocall:deck-theme";

/** The file types a Theme may be: a PowerPoint deck or template. */
export const THEME_FILE_TYPES = ".pptx,.potx";

/** Why a picked file can't be a Theme, or null if it may go. */
export const themeFileProblem = (file: File) =>
  pickedFileProblem(file, {
    accept: THEME_FILE_TYPES,
    unreadable: (name) =>
      `CoCall can't use “${name}” as a theme. Upload a PowerPoint deck or template (.pptx or .potx).`,
    limit: { megabytes: 20, as: "a theme" },
  });

/** Every Theme on offer: one's own uploads first, newest first, then the Presets. */
export const allThemes = (themes: DeckThemes): DeckTheme[] => [
  ...themes.uploaded,
  ...themes.presets,
];

/**
 * The Theme to start a Deck in: the one last chosen while it's still on offer, else the default.
 */
export function startingTheme(themes: DeckThemes, remembered: string | null): string {
  const offered = allThemes(themes);
  return offered.some((t) => t.key === remembered) ? remembered! : DEFAULT_THEME;
}

const SERIFS = new Set([
  "georgia",
  "rockwell",
  "garamond",
  "cambria",
  "constantia",
  "book antiqua",
  "palatino",
  "palatino linotype",
  "times new roman",
  "baskerville old face",
  "century schoolbook",
  "bookman old style",
]);

/**
 * A CSS font stack for a Theme's font: it shows in its own face where the browser's computer has
 * it (as any computer with Office does), else in a face of the same kind.
 */
export function fontStack(font: string): string {
  const fallback = SERIFS.has(font.toLowerCase())
    ? "Georgia, 'Times New Roman', serif"
    : "system-ui, -apple-system, 'Segoe UI', sans-serif";
  return `"${font.replaceAll('"', "")}", ${fallback}`;
}
