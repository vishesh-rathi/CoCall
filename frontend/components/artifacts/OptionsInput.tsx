import { XIcon } from "lucide-react";
import { type ClipboardEvent, type KeyboardEvent, type RefObject, useState } from "react";

import { CountedLabel, FieldError } from "@/components/artifacts/Fields";
import { COLUMN_LIMITS, withOption } from "@/lib/artifacts";
import { isComposing } from "@/lib/keyboard";
import { cn } from "@/lib/utils";

type Props = {
  ref: RefObject<HTMLInputElement | null>;
  id: string;
  options: string[];
  onChange: (update: (options: string[]) => string[]) => void;
  /** Typed but not yet an option: the form counts it on save. */
  pending: string;
  onPendingChange: (pending: string) => void;
  problem: string | undefined;
};

/** An Enum's options as chips, typed or pasted: Enter, a comma or leaving the box adds one. */
export function OptionsInput({
  ref,
  id,
  options,
  onChange,
  pending,
  onPendingChange,
  problem,
}: Props) {
  /** Whether some of what was last pasted didn't fit. */
  const [crowded, setCrowded] = useState(false);

  function add(typed: string[]) {
    onChange((current) => typed.reduce(withOption, current));
  }

  function commit() {
    add([pending]);
    onPendingChange("");
  }

  function handleType(typed: string) {
    setCrowded(false);
    // A typed comma separates options.
    const parts = typed.split(",");
    const rest = parts.pop() ?? "";
    if (parts.length) add(parts);
    onPendingChange(rest);
  }

  // A one-line input would run pasted lines together: each line, cell or comma-separated part
  // is an option of its own.
  function handlePaste(event: ClipboardEvent<HTMLInputElement>) {
    const pasted = event.clipboardData.getData("text");
    if (!/[,\n\t]/.test(pasted)) return;
    event.preventDefault();
    const parts = (pending + pasted).split(/[,\n\t]/);
    const rest = /[,\n\t]$/.test(pasted) ? "" : (parts.pop() ?? "");
    add(parts);
    onPendingChange(rest.slice(0, COLUMN_LIMITS.option));
    setCrowded(!allFit(options, [...parts, rest]));
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter" && !isComposing(event.nativeEvent) && pending.trim()) {
      event.preventDefault();
      commit();
    } else if (event.key === "Backspace" && !pending && options.length) {
      onChange((current) => current.slice(0, -1));
    }
  }

  return (
    <div className="space-y-1.5">
      <CountedLabel htmlFor={id} count={`${options.length} of ${COLUMN_LIMITS.options}`}>
        Options
      </CountedLabel>
      <div
        onClick={() => ref.current?.focus()}
        className={cn(
          "flex min-h-10 cursor-text flex-wrap items-center gap-1.5 rounded-lg border bg-card px-2 py-1.5 transition-[border-color,box-shadow] focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/30",
          problem && "border-destructive",
        )}
      >
        {options.map((existing) => (
          <span
            key={existing}
            className="inline-flex max-w-full items-center gap-0.5 rounded-md bg-muted py-0.5 pr-0.5 pl-2 text-xs"
          >
            <span className="truncate">{existing}</span>
            <button
              type="button"
              aria-label={`Remove option ${existing}`}
              onClick={() => onChange((current) => current.filter((other) => other !== existing))}
              className="grid size-4 place-items-center rounded text-muted-foreground outline-none hover:bg-foreground/10 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
            >
              <XIcon className="size-3" aria-hidden="true" />
            </button>
          </span>
        ))}
        <input
          ref={ref}
          id={id}
          value={pending}
          maxLength={COLUMN_LIMITS.option}
          autoComplete="off"
          disabled={options.length >= COLUMN_LIMITS.options}
          placeholder={options.length ? "Add another" : "e.g. Won, Lost, Open"}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? `${id}-hint ${id}-error` : `${id}-hint`}
          onChange={(event) => handleType(event.target.value)}
          onPaste={handlePaste}
          onKeyDown={handleKeyDown}
          onBlur={() => {
            if (pending.trim()) commit();
          }}
          className="h-6 min-w-32 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed"
        />
      </div>
      <FieldError id={`${id}-error`} problem={problem} />
      {crowded && (
        <p role="status" className="text-xs text-destructive">
          Some of what you pasted didn&apos;t fit: up to {COLUMN_LIMITS.options} options of{" "}
          {COLUMN_LIMITS.option} characters each.
        </p>
      )}
      <p id={`${id}-hint`} className="text-xs text-muted-foreground">
        Every value in this column will be one of these. Press Enter or type a comma to add one.
      </p>
    </div>
  );
}

/** Whether every one of `added` can join `options` whole. */
function allFit(options: string[], added: string[]): boolean {
  const distinct = new Set([...options, ...added].map((o) => o.trim().toLowerCase()));
  distinct.delete("");
  return (
    distinct.size <= COLUMN_LIMITS.options &&
    added.every((option) => option.trim().length <= COLUMN_LIMITS.option)
  );
}
