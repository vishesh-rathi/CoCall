import { useEffect, useLayoutEffect, useRef, useState } from "react";

/** How far below the window the end may be and still count as in view. */
const FOLLOW_THRESHOLD_PX = 160;

/** Where the list's end is: in view, below it (reading back), or above it (reading what's under). */
type EndIs = "in_view" | "below" | "above";

function whereIs(endTop: number): EndIs {
  if (endTop < 0) return "above";
  return endTop <= window.innerHeight + FOLLOW_THRESHOLD_PX ? "in_view" : "below";
}

/** Where an element is in the window, and how far the page was scrolled then. */
type Place = { top: number; scrollY: number };

function placeOf(element: HTMLElement): Place {
  return { top: element.getBoundingClientRect().top, scrollY: window.scrollY };
}

/** Whether the reader is selecting text in the list that ends at `end`. */
function selectingAbove(end: HTMLElement): boolean {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed) return false;
  return end.parentElement?.contains(selection.anchorNode) ?? false;
}

/**
 * Scrolls to what has grown onto the list since its end was at `last`. Where the end is then, or
 * null when the reader is past it and nothing moved.
 */
function keepInView(end: HTMLElement, last: Place | null): Place | null {
  const now = placeOf(end);
  const before = last ?? now;
  const moved = now.top - before.top;
  // On the page itself, so whatever the reader scrolled since isn't counted as growth.
  const grew = Math.max(0, moved + now.scrollY - before.scrollY);
  // Worked out, not taken from `endIs`: the scroll event that says so may still be to come.
  const was = whereIs(now.top - grew);
  if (was === "below") return null;
  // On a page already scrolled, the end stays where it was: new items push the older ones up,
  // not what's under the list down from beneath the reader's pointer. It moved less than the
  // list grew if the browser's own scroll anchoring made up for some of it.
  const pushed = Math.min(moved, grew);
  if (now.scrollY > 0 && pushed > 0) window.scrollBy(0, pushed);
  if (was === "in_view") end.scrollIntoView?.({ block: "nearest" });
  return placeOf(end);
}

/**
 * Keeps the newest item in view while `enabled`, unless the reader scrolled away: up to read
 * back, or down past the list to whatever the page has under it. `behind` is whether newer items
 * are out of view below.
 */
export function useFollowLatest(count: number, enabled: boolean) {
  const end = useRef<HTMLDivElement>(null);
  const last = useRef<Place | null>(null);
  const [endIs, setEndIs] = useState<EndIs>("in_view");

  useEffect(() => {
    const measure = () => {
      if (end.current) last.current = placeOf(end.current);
    };
    const onScroll = () => {
      measure();
      setEndIs(whereIs(last.current?.top ?? 0));
    };
    // Listening in the capture phase hears the list's own scroll box as well as the window's,
    // since scroll doesn't bubble.
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    // Anything else on the page may change size and move the end without a scroll.
    const resized = new ResizeObserver(measure);
    resized.observe(document.body);
    return () => {
      window.removeEventListener("scroll", onScroll, { capture: true });
      resized.disconnect();
    };
  }, []);

  // Before the browser paints, so nothing is seen to jump.
  useLayoutEffect(() => {
    if (!enabled || endIs === "below" || !end.current || selectingAbove(end.current)) return;
    const place = keepInView(end.current, last.current);
    if (place) last.current = place;
  }, [count, enabled, endIs]);

  const jumpToLatest = () => end.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  return { end, behind: endIs === "below", jumpToLatest };
}
