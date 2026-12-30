"use client";

import { SparklesIcon } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";

import { AskChat } from "@/components/ask/AskChat";
import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/utils";

const ASK_PANEL_ID = "ask-panel";
export const ASK_COMPOSER_ID = "ask-composer";
/** The room the page and its top bar leave on the right for the docked panel. */
export const DOCKED_INSET = "lg:pr-[26rem] 2xl:pr-[28rem]";

type Props = {
  meetingId: string;
  materialChanges?: number;
  open: boolean;
  docks: boolean;
  onOpen: () => void;
  onClose: () => void;
};

/**
 * Ask, docked to the window's right edge over its full height, top bar included (the top bar
 * makes room for it): it never runs past the screen, and the page beside it scrolls on its own. A small launcher in
 * the corner opens it. Below the docking width it opens as a sheet over the page instead.
 *
 * The chat stays mounted while closed, so a question still being answered keeps its answer; the
 * launcher shows it's working, then that an answer is waiting.
 */
export function AskDock({ meetingId, materialChanges, open, docks, onOpen, onClose }: Props) {
  const [pending, setPending] = useState(false);
  const [answerWaiting, setAnswerWaiting] = useState(false);
  const wasPending = useRef(false);

  useEffect(() => {
    if (wasPending.current && !pending && !open) setAnswerWaiting(true);
    wasPending.current = pending;
  }, [pending, open]);

  function handleOpen() {
    setAnswerWaiting(false);
    onOpen();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.key !== "Escape" || docks) return;
    // Escape inside the Clear chat dialog closes only the dialog.
    if (event.target instanceof Element && event.target.closest("[role=alertdialog]")) return;
    onClose();
  }

  return (
    <>
      <div
        id={ASK_PANEL_ID}
        hidden={!open}
        onKeyDown={handleKeyDown}
        className={cn(
          "fixed inset-0 z-50 flex flex-col bg-card",
          "lg:inset-auto lg:top-0 lg:right-0 lg:bottom-0 lg:z-50 lg:w-[26rem] lg:border-l lg:shadow-[-12px_0_32px_-24px_var(--shadow-ink)] 2xl:w-[28rem]",
          // A sheet fades in; the docked panel slides in as the page makes room for it.
          "animate-in duration-200 ease-out max-lg:fade-in lg:slide-in-from-right-full",
          !open && "hidden",
        )}
      >
        <AskChat
          meetingId={meetingId}
          materialChanges={materialChanges}
          composerId={ASK_COMPOSER_ID}
          onClose={onClose}
          onPendingChange={setPending}
          className="rounded-none bg-transparent shadow-none"
        />
      </div>
      {!open && (
        <button
          type="button"
          onClick={handleOpen}
          aria-controls={ASK_PANEL_ID}
          aria-expanded={false}
          aria-label={
            pending
              ? "Ask CoCall (answering)"
              : answerWaiting
                ? "Ask CoCall (an answer is waiting)"
                : "Ask CoCall"
          }
          className="group/launcher fixed right-5 bottom-5 z-30 flex h-11 animate-in items-center gap-2 rounded-full bg-brand pr-4.5 pl-3.5 text-[0.9375rem] font-semibold text-brand-foreground shadow-float transition-[transform,box-shadow,filter] duration-200 ease-out fade-in slide-in-from-bottom-2 hover:-translate-y-0.5 hover:brightness-105 focus-visible:ring-3 focus-visible:ring-ring/60 focus-visible:outline-none active:translate-y-0 active:scale-[0.97] sm:right-6 sm:bottom-6"
        >
          {pending ? (
            <Spinner className="size-4" />
          ) : (
            <SparklesIcon
              className="size-4 transition-transform duration-300 group-hover/launcher:rotate-12"
              aria-hidden="true"
            />
          )}
          Ask CoCall
          {answerWaiting && (
            <span
              aria-hidden="true"
              className="absolute -top-0.5 -right-0.5 size-3 rounded-full border-2 border-background bg-live"
            />
          )}
        </button>
      )}
    </>
  );
}
