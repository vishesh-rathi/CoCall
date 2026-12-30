import { SparklesIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * A quiet reminder that what's beside it is AI-generated and can be wrong (ADR 0016). Shown
 * wherever CoCall's AI speaks for itself: answers, Corrections, the voice and the meeting page.
 */
export function AiNote({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p
      className={cn(
        "flex items-start gap-1.5 text-[0.75rem] leading-[1.125rem] text-pretty text-muted-foreground",
        className,
      )}
    >
      <SparklesIcon
        className="mt-[0.1875rem] size-3 shrink-0 text-brand-ink/80"
        aria-hidden="true"
      />
      <span>{children}</span>
    </p>
  );
}
