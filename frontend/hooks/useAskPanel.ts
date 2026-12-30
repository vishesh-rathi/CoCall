"use client";

import { useEffect, useState } from "react";

import { useMediaQuery } from "@/hooks/useMediaQuery";
import { useStored } from "@/hooks/useStored";

/** Where the panel docks beside the page; narrower screens open it as a full sheet over it. */
const DOCKS_FROM = "(min-width: 1024px)";

/**
 * Whether the Ask panel is open. Docked, it opens as it was last left in this browser (closed at
 * first); as a sheet that would cover the page, it opens only when asked, and isn't remembered.
 */
export function useAskPanel(composerId: string) {
  const [stored, store] = useStored("cocall.askPanelOpen");
  const docks = useMediaQuery(DOCKS_FROM);
  const [sheetOpen, setSheetOpen] = useState(false);
  const open = docks ? stored === "true" : sheetOpen;

  function set(next: boolean) {
    if (docks) store(String(next));
    else setSheetOpen(next);
  }
  const show = () => set(true);
  const hide = () => set(false);
  /** Closes the sheet, for something to be seen on the page under it; docked, it covers nothing. */
  const uncoverPage = () => setSheetOpen(false);

  // The cursor goes to the question box whenever the panel opens.
  useEffect(() => {
    if (!open) return;
    const frame = requestAnimationFrame(() => document.getElementById(composerId)?.focus());
    return () => cancelAnimationFrame(frame);
  }, [open, composerId]);

  return { open, docks, show, hide, uncoverPage };
}
