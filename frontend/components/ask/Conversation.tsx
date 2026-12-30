"use client";

import { ArrowDownIcon, RotateCcwIcon, SparklesIcon } from "lucide-react";

import { Failure, Question, Reply, Thinking } from "@/components/ask/ConversationTurn";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { ChatTurn } from "@/hooks/useAskConversation";
import { useStickToEnd } from "@/hooks/useStickToEnd";

const SUGGESTIONS = [
  "Summarise the call so far",
  "What has the client asked about?",
  "Which numbers have been quoted?",
  "What are the next steps?",
];

export function Conversation({
  meetingId,
  turns,
  loadError,
  onReload,
  onSuggest,
  onRetry,
  onDismiss,
}: {
  meetingId: string;
  turns: ChatTurn[] | null;
  loadError: string | null;
  onReload: () => void;
  onSuggest: (question: string) => void;
  onRetry: (key: string) => void;
  onDismiss: (key: string) => void;
}) {
  const { scroller, last, awayFromEnd, onScroll, jumpToEnd } = useStickToEnd(turns);

  const failed = loadError && <LoadFailed error={loadError} onReload={onReload} />;
  if (turns === null && failed) {
    return <div className="scrollbar-slim min-h-0 flex-1 overflow-y-auto">{failed}</div>;
  }

  if (turns === null) {
    return (
      <div
        aria-busy="true"
        aria-label="Loading your conversation"
        className="min-h-0 flex-1 space-y-5 px-4 py-6 sm:px-5"
      >
        <Skeleton className="ml-auto h-9 w-2/5 rounded-2xl" />
        <div className="flex gap-3">
          <Skeleton className="size-7 shrink-0 rounded-lg" />
          <div className="w-full space-y-2">
            <Skeleton className="h-4 w-4/5" />
            <Skeleton className="h-4 w-3/5" />
          </div>
        </div>
      </div>
    );
  }

  const pending = turns.some((turn) => turn.state === "pending");
  if (turns.length === 0) {
    return (
      <>
        {failed}
        <EmptyConversation onSuggest={onSuggest} />
      </>
    );
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      {failed}
      <div
        ref={scroller}
        onScroll={onScroll}
        role="log"
        aria-label="Conversation"
        aria-live="polite"
        tabIndex={0}
        className="scrollbar-slim relative min-h-0 flex-1 overflow-y-auto overscroll-contain focus-visible:outline-none"
      >
        <ol aria-label="Questions and answers" className="space-y-6 px-4 py-5 sm:px-5">
          {turns.map((turn, index) => (
            <li
              key={turn.key}
              ref={index === turns.length - 1 ? last : undefined}
              className="space-y-3"
            >
              <Question text={turn.question} />
              {turn.state === "answered" && <Reply meetingId={meetingId} turn={turn.turn} />}
              {turn.state === "pending" && <Thinking />}
              {turn.state === "failed" && (
                <Failure
                  error={turn.error}
                  onRetry={pending ? undefined : () => onRetry(turn.key)}
                  onDismiss={() => onDismiss(turn.key)}
                />
              )}
            </li>
          ))}
        </ol>
      </div>
      {awayFromEnd && (
        <Button
          variant="outline"
          size="icon"
          aria-label="Jump to the latest message"
          onClick={jumpToEnd}
          className="surface-raised absolute bottom-3 left-1/2 -translate-x-1/2 animate-rise rounded-full"
        >
          <ArrowDownIcon />
        </Button>
      )}
    </div>
  );
}

/** A failed read of the conversation; whatever was already read stays on screen under it. */
function LoadFailed({ error, onReload }: { error: string; onReload: () => void }) {
  return (
    <div className="shrink-0 px-4 py-6 sm:px-5">
      <ErrorAlert>
        <span>Couldn&apos;t load your conversation: {error}</span>
        <Button variant="outline" size="sm" className="mt-2 bg-card" onClick={onReload}>
          <RotateCcwIcon data-icon="inline-start" />
          Try again
        </Button>
      </ErrorAlert>
    </div>
  );
}

function EmptyConversation({ onSuggest }: { onSuggest: (question: string) => void }) {
  return (
    <div className="scrollbar-slim flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-4 py-8 text-center sm:px-5">
      <div className="relative grid size-14 place-items-center">
        <span
          aria-hidden="true"
          className="absolute inset-0 rounded-2xl bg-brand-soft/60 blur-lg dark:bg-brand/15"
        />
        <span className="relative grid size-12 place-items-center rounded-2xl bg-card text-brand-ink shadow-[var(--shadow-raised)]">
          <SparklesIcon className="size-5" aria-hidden="true" />
        </span>
      </div>
      <p className="mt-4 font-display text-lg font-semibold tracking-[-0.02em]">
        Ask anything about this call
      </p>
      <p className="mt-1.5 max-w-sm text-sm leading-relaxed text-pretty text-muted-foreground">
        CoCall answers from what&apos;s been said and the meeting&apos;s Materials, and says so when
        they don&apos;t hold the answer. Follow-up questions work too.
      </p>
      <ul
        aria-label="Suggested questions"
        className="mt-5 flex max-w-xl flex-wrap justify-center gap-2"
      >
        {SUGGESTIONS.map((suggestion) => (
          <li key={suggestion}>
            <button
              type="button"
              onClick={() => onSuggest(suggestion)}
              className="rounded-full border bg-card px-3 py-1.5 text-[0.8125rem] text-foreground/85 transition-colors hover:border-brand/40 hover:bg-brand-soft/40 hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
            >
              {suggestion}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
