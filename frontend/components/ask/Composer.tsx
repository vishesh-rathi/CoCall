"use client";

import { ArrowUpIcon } from "lucide-react";
import {
  type FormEvent,
  type KeyboardEvent,
  type RefObject,
  useLayoutEffect,
  useState,
} from "react";

import { AiNote } from "@/components/common/AiNote";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { isComposing } from "@/lib/keyboard";
import { cn } from "@/lib/utils";

const MAX_QUESTION_LENGTH = 2000;
/** The counter shows once a question is this close to the limit. */
const COUNTER_FROM = MAX_QUESTION_LENGTH - 300;
const MAX_COMPOSER_PX = 192;

export function Composer({
  ref,
  id,
  value,
  onChange,
  onSubmit,
  canSend,
  busy,
}: {
  /** The question box, owned by the chat so it can put the cursor back after sending. */
  ref: RefObject<HTMLTextAreaElement | null>;
  id?: string;
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  canSend: boolean;
  busy: boolean;
}) {
  // Grows with what's typed, up to a few lines, then scrolls.
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, MAX_COMPOSER_PX)}px`;
  }, [ref, value]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canSend) onSubmit();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter sends; Shift+Enter is a new line; Enter that confirms an IME composition is neither.
    if (event.key !== "Enter" || event.shiftKey || isComposing(event.nativeEvent)) return;
    event.preventDefault();
    if (canSend) onSubmit();
  }

  const counting = value.length >= COUNTER_FROM;
  // While typing, the keys matter more than the reminder, and there's room for only one. A
  // sent question empties the box, so the reminder is back as the answer comes in.
  const [focused, setFocused] = useState(false);
  const typing = focused && value.length > 0;

  return (
    <form onSubmit={handleSubmit} className="shrink-0 border-t px-4 pt-3 pb-3.5 sm:px-5">
      <div className="flex items-end gap-2 rounded-xl border bg-card py-1.5 pr-1.5 pl-3.5 transition-[border-color,box-shadow] focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/30">
        <textarea
          ref={ref}
          rows={1}
          id={id}
          aria-label="Your question"
          placeholder="Ask about the call or its Materials…"
          maxLength={MAX_QUESTION_LENGTH}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={handleKeyDown}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          className="scrollbar-slim max-h-48 min-h-8 flex-1 resize-none bg-transparent py-1.5 text-[0.9375rem] leading-relaxed outline-none placeholder:text-muted-foreground"
        />
        <Button
          type="submit"
          size="icon"
          aria-label={busy ? "Answering…" : "Send"}
          disabled={!canSend}
          className="mb-0.5 rounded-lg"
        >
          {busy ? <Spinner /> : <ArrowUpIcon />}
        </Button>
      </div>
      <div className="mt-2 flex min-h-[1.125rem] items-center justify-between gap-3 px-1 text-xs text-muted-foreground">
        {typing ? (
          <span className="min-w-0 truncate whitespace-nowrap">
            <Kbd>Enter</Kbd> to send · <Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> new line
          </span>
        ) : (
          <AiNote className="min-w-0">AI can be wrong. Check the sources.</AiNote>
        )}
        {counting && (
          <span
            className={cn(
              "tabular shrink-0",
              value.length >= MAX_QUESTION_LENGTH && "font-medium text-destructive",
            )}
          >
            {value.length.toLocaleString()}/{MAX_QUESTION_LENGTH.toLocaleString()}
          </span>
        )}
      </div>
    </form>
  );
}

function Kbd({ children }: { children: string }) {
  return (
    <kbd className="rounded border bg-muted/60 px-1 py-px font-sans text-[0.6875rem] text-foreground/75">
      {children}
    </kbd>
  );
}
