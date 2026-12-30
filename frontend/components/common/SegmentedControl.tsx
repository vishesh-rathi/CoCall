"use client";

import {
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

type Option<T extends string> = {
  value: T;
  label: string;
  /** Shown before the label, hidden from screen readers. */
  leading?: ReactNode;
  hint?: string;
  /** Shown but not choosable (not offered yet); its hint says why. */
  disabled?: boolean;
};

type Props<T extends string> = {
  options: Option<T>[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
  size?: "sm" | "md";
} & ({ "aria-label": string } | { "aria-labelledby": string });

/**
 * One choice among a few: a recessed track with a raised thumb that glides to the chosen option.
 * A radio group to assistive tech, with arrow keys moving the choice.
 */
export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  className,
  size = "md",
  ...labelling
}: Props<T>) {
  const track = useRef<HTMLDivElement>(null);
  const items = useRef(new Map<T, HTMLButtonElement>());
  const [thumb, setThumb] = useState<{ left: number; width: number } | null>(null);

  const measure = useCallback(() => {
    const chosen = items.current.get(value);
    if (chosen) setThumb({ left: chosen.offsetLeft, width: chosen.offsetWidth });
  }, [value]);

  useLayoutEffect(() => {
    measure();
    if (typeof ResizeObserver === "undefined" || !track.current) return;
    const observer = new ResizeObserver(measure);
    observer.observe(track.current);
    return () => observer.disconnect();
  }, [measure]);

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const choosable = options.filter((option) => !option.disabled);
    const index = choosable.findIndex((option) => option.value === value);
    const next = choosable[(index + step + choosable.length) % choosable.length];
    if (!next) return;
    onChange(next.value);
    items.current.get(next.value)?.focus();
  }

  return (
    <div
      ref={track}
      role="radiogroup"
      onKeyDown={handleKeyDown}
      className={cn(
        "relative inline-flex items-stretch rounded-[0.625rem] bg-muted p-[3px] shadow-[inset_0_1px_2px_oklch(0.35_0.06_50/6%)]",
        size === "sm" ? "h-8" : "h-9",
        className,
      )}
      {...labelling}
    >
      {thumb && (
        <span
          aria-hidden="true"
          style={{ transform: `translateX(${thumb.left - 3}px)`, width: thumb.width }}
          className="absolute inset-y-[3px] left-[3px] rounded-[0.4375rem] bg-card shadow-[0_1px_2px_oklch(0.35_0.06_50/10%),0_0_0_0.5px_oklch(0.35_0.06_50/8%)] transition-[transform,width] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] dark:bg-secondary dark:shadow-[0_1px_2px_oklch(0_0_0/40%),inset_0_1px_0_oklch(1_0_0/6%)]"
        />
      )}
      {options.map((option) => {
        const checked = option.value === value;
        const item = (
          <button
            key={option.value}
            ref={(element) => {
              if (element) items.current.set(option.value, element);
              else items.current.delete(option.value);
            }}
            type="button"
            role="radio"
            aria-checked={checked}
            // aria-disabled, not disabled: a disabled button gets no hover, so no hint.
            aria-disabled={option.disabled || undefined}
            tabIndex={checked ? 0 : -1}
            onClick={() => !option.disabled && onChange(option.value)}
            className={cn(
              "relative z-10 inline-flex flex-1 items-center justify-center gap-1.5 rounded-[0.4375rem] font-semibold whitespace-nowrap transition-[color,transform] duration-200 outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
              size === "sm" ? "px-2.5 text-xs" : "px-3 text-sm",
              checked
                ? "text-brand-ink"
                : option.disabled
                  ? "cursor-not-allowed text-muted-foreground/70"
                  : "text-muted-foreground hover:text-foreground active:scale-95",
            )}
          >
            {option.leading && <span aria-hidden="true">{option.leading}</span>}
            {option.label}
          </button>
        );
        if (!option.hint) return item;
        return (
          <Tooltip key={option.value}>
            <TooltipTrigger asChild>{item}</TooltipTrigger>
            <TooltipContent>{option.hint}</TooltipContent>
          </Tooltip>
        );
      })}
    </div>
  );
}
