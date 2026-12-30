"use client";

import { type MouseEvent, useEffect, useState } from "react";
import { toast } from "sonner";

const COPIED_FOR_MS = 1500;

/**
 * Copying a piece of text, from a copy button or by clicking the text itself. A click that ends
 * a text selection, or lands on a link or control inside, is left alone.
 */
export function useClickToCopy(text: string) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const reset = setTimeout(() => setCopied(false), COPIED_FOR_MS);
    return () => clearTimeout(reset);
  }, [copied]);

  async function copy(): Promise<boolean> {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // The Clipboard API is refused on plain-HTTP addresses and in some embedded browsers.
      if (!copyBySelecting(text)) {
        toast.error("Couldn't copy to the clipboard");
        return false;
      }
    }
    setCopied(true);
    return true;
  }

  async function onClick(event: MouseEvent<HTMLElement>) {
    if (window.getSelection()?.toString()) return;
    if ((event.target as HTMLElement).closest("a, button, summary, input, textarea")) return;
    if (await copy()) toast.success("Copied", { duration: COPIED_FOR_MS });
  }

  return { copied, copy, onClick };
}

/** The older way to copy: select the text in an off-screen field and ask the page to copy it. */
function copyBySelecting(text: string): boolean {
  const field = document.createElement("textarea");
  field.value = text;
  field.setAttribute("readonly", "");
  field.style.cssText = "position:fixed;top:0;left:-9999px;opacity:0";
  const active = document.activeElement as HTMLElement | null;
  document.body.append(field);
  field.select();
  try {
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    field.remove();
    active?.focus({ preventScroll: true });
  }
}
