import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * What a card or panel shows while it has nothing yet: an icon, a short headline that says what
 * will be here, and one line on how it gets there. Compact in side cards, roomy in big panels.
 */
export function EmptyState({
  icon: Icon,
  title,
  children,
  size = "sm",
  tone = "neutral",
  className,
}: {
  icon: LucideIcon;
  title: string;
  children?: ReactNode;
  size?: "sm" | "lg";
  /** "positive" for an all-clear, such as no Corrections. */
  tone?: "neutral" | "brand" | "positive";
  className?: string;
}) {
  const large = size === "lg";
  return (
    <div
      className={cn(
        "flex animate-rise flex-col items-center text-center",
        large
          ? "px-6 py-16 sm:py-20"
          : "rounded-xl border border-dashed bg-faint/50 px-4 py-6 dark:bg-white/[0.02]",
        className,
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "relative grid place-items-center ring-1 ring-inset",
          large ? "mb-5 size-14 rounded-2xl" : "mb-3 size-10 rounded-xl",
          TONES[tone],
        )}
      >
        <Icon className={large ? "size-6" : "size-[1.125rem]"} strokeWidth={1.75} />
      </span>
      <p
        className={cn(
          "font-display font-semibold tracking-[-0.015em] text-foreground",
          large ? "text-xl" : "text-[0.9375rem]",
        )}
      >
        {title}
      </p>
      {children && (
        <p
          className={cn(
            "mt-1.5 text-pretty text-muted-foreground",
            large
              ? "max-w-sm text-[0.9375rem] leading-relaxed"
              : "max-w-[16rem] text-[0.8125rem] leading-relaxed",
          )}
        >
          {children}
        </p>
      )}
    </div>
  );
}

const TONES = {
  neutral: "bg-card text-muted-foreground ring-border shadow-[0_1px_2px_oklch(0_0_0/0.05)]",
  brand: "bg-brand-soft/70 text-brand-ink ring-brand/15",
  positive:
    "bg-[oklch(0.95_0.04_155)] text-[oklch(0.48_0.11_155)] ring-[oklch(0.85_0.07_155)] dark:bg-[oklch(0.3_0.05_155/0.5)] dark:text-[oklch(0.82_0.1_155)] dark:ring-[oklch(0.6_0.08_155/0.3)]",
};
