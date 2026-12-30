import type { CSSProperties } from "react";

import { cn } from "@/lib/utils";

/** A hue fixed by the name, so a person keeps their colour wherever they appear. */
export function speakerHue(name: string): number {
  let hash = 0;
  for (const char of name) hash = (hash * 31 + char.codePointAt(0)!) >>> 0;
  return hash % 360;
}

function initials(name: string): string {
  return name
    .split(/[\s@.]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => [...word][0]!.toUpperCase())
    .join("");
}

type Props = { name: string; size?: "sm" | "md"; className?: string };

/** Initials on a soft tint of the person's hue. */
export function SpeakerAvatar({ name, size = "md", className }: Props) {
  return (
    <span
      aria-hidden="true"
      style={{ "--hue": speakerHue(name) } as CSSProperties}
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-full font-semibold tracking-tight select-none",
        "bg-[oklch(0.9_0.07_var(--hue))] text-[oklch(0.38_0.13_var(--hue))] shadow-[inset_0_0_0_1px_oklch(0.42_0.11_var(--hue)/0.1)]",
        "dark:bg-[oklch(0.38_0.09_var(--hue))] dark:text-[oklch(0.92_0.08_var(--hue))]",
        size === "sm" ? "size-6 text-[0.6875rem]" : "size-8 text-xs",
        className,
      )}
    >
      {initials(name)}
    </span>
  );
}
