"use client";

import { useLayoutEffect, useRef, useState } from "react";

import type { ChatTurn } from "@/hooks/useAskConversation";

/** How far from the end still counts as "at the latest message". */
const NEAR_END_PX = 48;

/**
 * Keeps the Ask conversation's scroller at its latest turn while the reader is there, and says
 * when they've scrolled away from it. `scroller` goes on the scrolling element (with `onScroll`),
 * `last` on the last turn.
 */
export function useStickToEnd(turns: ChatTurn[] | null) {
  const scroller = useRef<HTMLDivElement>(null);
  const last = useRef<HTMLLIElement>(null);
  const following = useRef(true);
  const shown = useRef(false);
  const [awayFromEnd, setAwayFromEnd] = useState(false);
  const lastKey = turns?.at(-1)?.key;
  const lastState = turns?.at(-1)?.state;

  function onScroll() {
    const element = scroller.current;
    if (!element) return;
    const near = element.scrollHeight - element.scrollTop - element.clientHeight <= NEAR_END_PX;
    following.current = near;
    setAwayFromEnd(!near);
  }

  function jumpToEnd() {
    following.current = true;
    const element = scroller.current;
    if (element) scrollWithin(element, element.scrollHeight, true);
  }

  // A new question always brings the conversation to its end; an answer arriving while the
  // reader has scrolled back to read something earlier leaves them where they are. A long
  // answer is shown from its question, so its start is never scrolled past.
  useLayoutEffect(() => {
    const element = scroller.current;
    if (!element || turns === null) return;
    const firstShowing = !shown.current;
    shown.current = true;
    if (lastState === "pending") following.current = true;
    if (!following.current) return;
    const turnTop = (last.current?.offsetTop ?? 0) - 16;
    const end = element.scrollHeight - element.clientHeight;
    scrollWithin(element, Math.max(0, Math.min(end, turnTop)), !firstShowing);
    // An answer taller than the view leaves the reader above the end, on purpose.
    setAwayFromEnd(end - Math.min(end, turnTop) > NEAR_END_PX);
  }, [turns, lastKey, lastState]);

  return { scroller, last, awayFromEnd, onScroll, jumpToEnd };
}

function scrollWithin(element: HTMLElement, top: number, smooth: boolean) {
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  if (typeof element.scrollTo === "function") {
    element.scrollTo({ top, behavior: smooth && !reduced ? "smooth" : "auto" });
  } else {
    element.scrollTop = top;
  }
}
