"use client";

import { LockIcon, SparklesIcon, XIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ClearConversation } from "@/components/ask/ClearConversation";
import { Composer } from "@/components/ask/Composer";
import { Conversation } from "@/components/ask/Conversation";
import { Button } from "@/components/ui/button";
import { useAskConversation } from "@/hooks/useAskConversation";
import { cn } from "@/lib/utils";

type Props = {
  meetingId: string;
  materialChanges?: number;
  /** The question box's id, for whatever opens the chat to put the cursor there. */
  composerId?: string;
  /** Shows a close button that calls it. */
  onClose?: () => void;
  /** Told whenever a question starts or stops being answered. */
  onPendingChange?: (pending: boolean) => void;
  className?: string;
};

/**
 * A private conversation with CoCall about the call and its Materials. Each person has their own,
 * kept by the backend, and follow-ups are read against it. One question is answered at a time.
 * It fills its container's height, scrolling the conversation between a fixed header and composer.
 */
export function AskChat({
  meetingId,
  materialChanges,
  composerId,
  onClose,
  onPendingChange,
  className,
}: Props) {
  const { turns, loadError, pending, send, retry, dismiss, clear, reload } = useAskConversation(
    meetingId,
    materialChanges,
  );
  const [draft, setDraft] = useState("");
  const composer = useRef<HTMLTextAreaElement>(null);
  const loaded = turns !== null;
  const empty = loaded && turns.length === 0;

  useEffect(() => onPendingChange?.(pending), [pending, onPendingChange]);

  function submit(question: string) {
    const asked = question.trim();
    if (!asked || pending || !loaded) return;
    send(asked);
    setDraft("");
    composer.current?.focus();
  }

  return (
    <section
      aria-labelledby="ask-heading"
      className={cn("surface flex h-full min-h-0 flex-col overflow-hidden rounded-2xl", className)}
    >
      {/* As tall as the app's top bar, so the two line up where the panel docks over it. */}
      <header className="flex h-[calc(3.5rem+1px)] shrink-0 items-center justify-between gap-2 border-b px-4 sm:px-5">
        <div className="min-w-0 space-y-0.5">
          <h2
            id="ask-heading"
            className="flex items-center gap-2 font-display text-[0.9375rem] leading-tight font-semibold tracking-[-0.015em]"
          >
            <SparklesIcon className="size-4 text-brand-ink" aria-hidden="true" />
            Ask CoCall
          </h2>
          <p className="flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground">
            <LockIcon className="size-3 shrink-0" aria-hidden="true" />
            <span className="truncate">Private to you · can use Internal Materials</span>
          </p>
        </div>
        <div className="-mr-1.5 flex shrink-0 items-center gap-0.5">
          <ClearConversation
            disabled={!loaded || empty || pending}
            onClear={async () => {
              if (!(await clear())) return;
              setDraft("");
              composer.current?.focus();
            }}
          />
          {onClose && (
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Close the Ask panel"
              title="Close"
              onClick={onClose}
              className="text-muted-foreground hover:text-foreground"
            >
              <XIcon />
            </Button>
          )}
        </div>
      </header>

      <Conversation
        meetingId={meetingId}
        turns={turns}
        loadError={loadError}
        onReload={reload}
        onSuggest={submit}
        onRetry={retry}
        onDismiss={dismiss}
      />

      <Composer
        ref={composer}
        id={composerId}
        value={draft}
        onChange={setDraft}
        onSubmit={() => submit(draft)}
        canSend={loaded && !pending && draft.trim() !== ""}
        busy={pending}
      />
    </section>
  );
}
