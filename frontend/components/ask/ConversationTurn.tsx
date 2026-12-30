"use client";

import { CircleAlertIcon, RotateCcwIcon, SparklesIcon, XIcon } from "lucide-react";

import { AnswerMarkdown } from "@/components/ask/AnswerMarkdown";
import { AnswerSources } from "@/components/ask/AnswerSources";
import { CopyButton } from "@/components/common/CopyButton";
import { Button } from "@/components/ui/button";
import { useClickToCopy } from "@/hooks/useClickToCopy";
import type { AskTurn } from "@/lib/api";
import { formatIst } from "@/lib/time";
import { cn } from "@/lib/utils";

export function Question({ text }: { text: string }) {
  const clipboard = useClickToCopy(text);
  return (
    <div className="flex justify-end pl-8">
      <p
        title="Click to copy"
        onClick={clipboard.onClick}
        className={cn(
          "cursor-copy rounded-2xl rounded-br-md bg-brand-soft/70 px-3.5 py-2 text-[0.9375rem] leading-relaxed break-words whitespace-pre-wrap text-foreground transition-colors duration-300 dark:bg-brand-soft/60",
          clipboard.copied && "bg-brand-soft dark:bg-brand-soft",
        )}
      >
        {text}
      </p>
    </div>
  );
}

function CoCallMark() {
  return (
    <div
      aria-hidden="true"
      className="grid size-7 shrink-0 place-items-center rounded-lg bg-brand-soft text-brand-ink"
    >
      <SparklesIcon className="size-3.5" />
    </div>
  );
}

export function Reply({ meetingId, turn }: { meetingId: string; turn: AskTurn }) {
  const clipboard = useClickToCopy(turn.answer);
  return (
    <div className="group/reply flex gap-3">
      <CoCallMark />
      <div className="min-w-0 flex-1 space-y-1.5 pt-0.5">
        <span className="sr-only">CoCall:</span>
        <div
          title="Click to copy"
          onClick={clipboard.onClick}
          className={cn(
            "-mx-2 -my-1 cursor-copy rounded-lg px-2 py-1 transition-colors duration-300",
            clipboard.copied && "bg-brand-soft/50",
          )}
        >
          <AnswerMarkdown
            text={turn.answer}
            className="text-[0.9375rem] leading-relaxed break-words text-foreground/90"
          />
        </div>
        <AnswerSources meetingId={meetingId} turn={turn} />
        <div
          data-found={turn.found}
          className="flex items-center gap-1 text-xs text-muted-foreground transition-opacity [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:group-focus-within/reply:opacity-100 [@media(hover:hover)]:group-hover/reply:opacity-100"
        >
          <CopyButton label="Copy answer" copied={clipboard.copied} onCopy={clipboard.copy} />
          <time dateTime={turn.asked_at} className="tabular px-1">
            {formatIst(turn.asked_at)}
          </time>
        </div>
      </div>
    </div>
  );
}

export function Thinking() {
  return (
    <div aria-busy="true" className="flex gap-3">
      <CoCallMark />
      <p className="flex items-center gap-2 pt-1 text-sm text-muted-foreground">
        <span aria-hidden="true" className="flex gap-1">
          {[0, 1, 2].map((dot) => (
            <span
              key={dot}
              className="size-1.5 animate-blink rounded-full bg-brand-ink/70"
              style={{ animationDelay: `${dot * 180}ms` }}
            />
          ))}
        </span>
        Thinking…
      </p>
    </div>
  );
}

export function Failure({
  error,
  onRetry,
  onDismiss,
}: {
  error: string;
  onRetry: (() => void) | undefined;
  onDismiss: () => void;
}) {
  return (
    <div className="flex gap-3">
      <CoCallMark />
      <div
        role="alert"
        className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-destructive/25 bg-destructive/[0.06] px-3 py-2 text-sm"
      >
        <span className="flex min-w-0 items-center gap-2 text-destructive">
          <CircleAlertIcon className="size-4 shrink-0" aria-hidden="true" />
          {error}
        </span>
        <span className="ml-auto flex gap-1.5">
          <Button
            variant="outline"
            size="sm"
            className="bg-card"
            disabled={!onRetry}
            onClick={onRetry}
          >
            <RotateCcwIcon data-icon="inline-start" />
            Retry
          </Button>
          <Button variant="ghost" size="sm" onClick={onDismiss} aria-label="Remove this question">
            <XIcon data-icon="inline-start" />
            Remove
          </Button>
        </span>
      </div>
    </div>
  );
}
