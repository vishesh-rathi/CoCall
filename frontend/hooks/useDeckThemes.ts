"use client";

import { useState } from "react";

import {
  type DeckTheme,
  type DeckThemes,
  listDeckThemes,
  removeDeckTheme,
  uploadDeckTheme,
} from "@/lib/api";

/**
 * The Deck Themes on offer, null until `load` first lists them: only when a Deck is being asked
 * for, so the Panel doesn't fetch them otherwise. The changes throw, so the form can show why
 * next to what was tried.
 */
export function useDeckThemes() {
  const [themes, setThemes] = useState<DeckThemes | null>(null);
  const [loading, setLoading] = useState(false);
  /** Whether the latest listing failed, to offer it again. */
  const [failed, setFailed] = useState(false);

  /** Lists them once; later calls keep what's listed. */
  async function load() {
    if (themes !== null || loading) return;
    setLoading(true);
    setFailed(false);
    try {
      setThemes(await listDeckThemes());
    } catch (failure) {
      setFailed(true);
      throw failure;
    } finally {
      setLoading(false);
    }
  }

  /** Kept and listed first among one's own; throws why a file can't be a Theme. */
  async function upload(file: File): Promise<DeckTheme> {
    const kept = await uploadDeckTheme(file);
    setThemes((current) =>
      current ? { ...current, uploaded: [kept, ...current.uploaded] } : current,
    );
    return kept;
  }

  async function remove(key: string) {
    await removeDeckTheme(key);
    setThemes((current) =>
      current ? { ...current, uploaded: current.uploaded.filter((t) => t.key !== key) } : current,
    );
  }

  return { themes, failed, load, upload, remove };
}
