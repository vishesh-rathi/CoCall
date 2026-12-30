"use client";

import { useCallback, useSyncExternalStore } from "react";

const CHANGED = "cocall:stored";

function subscribe(onChange: () => void) {
  const fromAnotherTab = (event: StorageEvent) => {
    if (event.key === null) memory.clear();
    else memory.delete(event.key);
    onChange();
  };
  window.addEventListener("storage", fromAnotherTab);
  window.addEventListener(CHANGED, onChange);
  return () => {
    window.removeEventListener("storage", fromAnotherTab);
    window.removeEventListener(CHANGED, onChange);
  };
}

function read(key: string): string | null {
  const pending = memory.get(key);
  if (pending !== undefined) return pending;
  try {
    return window.localStorage.getItem(key);
  } catch {
    // Storage blocked (private mode, say): what this page wrote still holds while it's open.
    return null;
  }
}

/** Writes a value this browser keeps, and tells every `useStored` of it (in other tabs too). */
function writeStored(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
    memory.delete(key);
  } catch {
    memory.set(key, value); // Not kept across reloads, but this page still sees it.
  }
  window.dispatchEvent(new Event(CHANGED));
}

/** Where storage is blocked, values still hold for the page's lifetime. */
const memory = new Map<string, string>();

/**
 * A string this browser keeps under `key`, or null; null while rendering on the server. Updates
 * when any tab writes it.
 */
export function useStored(key: string): [string | null, (value: string) => void] {
  const value = useSyncExternalStore(
    subscribe,
    () => read(key),
    () => null,
  );
  const write = useCallback((next: string) => writeStored(key, next), [key]);
  return [value, write];
}
