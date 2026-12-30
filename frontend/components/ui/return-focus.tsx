"use client";

import { type RefObject, useInsertionEffect, useRef } from "react";

type FocusHandlers = { onCloseAutoFocus?: (event: Event) => void };

/**
 * Focus back where it was when a dialog closes. Radix returns it to the dialog's trigger, so one
 * opened from code, which has none, would leave a keyboard user at the top of the page.
 */
export function useReturnFocus({ onCloseAutoFocus }: FocusHandlers) {
  const openerRef = useRef<Element | null>(null);

  function handleCloseAutoFocus(event: Event) {
    onCloseAutoFocus?.(event);
    if (event.defaultPrevented) return;
    if (!(openerRef.current instanceof HTMLElement) || !openerRef.current.isConnected) return;
    event.preventDefault();
    openerRef.current.focus();
  }

  return { openerRef, handleCloseAutoFocus };
}

/** Rendered inside the dialog. An insertion effect runs before any `autoFocus` moves the focus. */
export function RememberOpener({ openerRef }: { openerRef: RefObject<Element | null> }) {
  useInsertionEffect(() => {
    openerRef.current = document.activeElement;
  }, [openerRef]);
  return null;
}
