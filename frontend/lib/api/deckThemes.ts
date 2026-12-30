import { z } from "zod";

import { NoContent, request, upload } from "@/lib/api/http";

/** A Theme's colours as #RRGGBB and its fonts: enough to draw its swatch (ADR 0022). */
const LookSchema = z.object({
  /** The content slides' background. */
  background: z.string(),
  ink: z.string(),
  /** Headings in the body, key figures, table headers. */
  strong: z.string(),
  /** Rules, bullets, card edges. */
  accent: z.string(),
  /** The cover slide's background, and the text on it. */
  cover: z.string(),
  on_cover: z.string(),
  /** Chart colours, in order. */
  series: z.array(z.string()),
  heading_font: z.string(),
  body_font: z.string(),
  dark: z.boolean(),
});

const DeckThemeSchema = z.object({
  /** What a Deck's request names it by: a Preset's key, or an uploaded Theme's id. */
  key: z.string(),
  name: z.string(),
  uploaded: z.boolean(),
  /** What a Preset suits, in a few words; empty for an uploaded Theme. */
  blurb: z.string(),
  /** Whose palette a Preset's is. */
  credit: z.string(),
  look: LookSchema,
  /** An uploaded Theme's first slide as a `data:` URL, if its file had one. */
  thumbnail: z.string().nullable(),
});

const DeckThemesSchema = z.object({
  /** The default first. */
  presets: z.array(DeckThemeSchema),
  /** The signed-in person's own, newest first. */
  uploaded: z.array(DeckThemeSchema),
});

export type DeckThemeLook = z.infer<typeof LookSchema>;
export type DeckTheme = z.infer<typeof DeckThemeSchema>;
export type DeckThemes = z.infer<typeof DeckThemesSchema>;

const THEMES_PATH = "/api/deck-themes";

export const listDeckThemes = () => request(DeckThemesSchema, "GET", THEMES_PATH);
/** Kept for the signed-in person once read; throws why a file can't be a Theme. */
export const uploadDeckTheme = (file: File) => upload(DeckThemeSchema, THEMES_PATH, file);
/** Off their list; Decks already made in it keep it. */
export const removeDeckTheme = (key: string) =>
  request(NoContent, "DELETE", `${THEMES_PATH}/${encodeURIComponent(key)}`);
