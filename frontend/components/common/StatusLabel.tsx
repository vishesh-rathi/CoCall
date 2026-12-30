import type { ComponentType, ReactNode } from "react";

import { cn } from "@/lib/utils";

const TONES = {
  neutral: "",
  failed: "font-medium text-destructive",
  ready: "text-[oklch(0.48_0.12_150)] dark:text-success",
};

export type Status = {
  icon: ComponentType<{ className?: string; "aria-hidden"?: "true" }>;
  tone: keyof typeof TONES;
};

/** How far a Material or an Artifact has got, in a word beside its icon. */
export function StatusLabel({
  icon: Icon,
  tone,
  className,
  children,
}: Status & { className: string; children: ReactNode }) {
  return (
    <span className={cn("inline-flex items-center gap-1", className, TONES[tone])}>
      <Icon className="size-3" aria-hidden="true" />
      {children}
    </span>
  );
}
