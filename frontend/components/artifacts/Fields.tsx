import type { ComponentProps } from "react";

import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/** A field's label, with how much of its limit is used at the other end of the line. */
export function CountedLabel({
  children,
  count,
  full = false,
  ...label
}: ComponentProps<"label"> & { count: string; full?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <Label className="text-xs text-muted-foreground" {...label}>
        {children}
      </Label>
      <span
        className={cn(
          "tabular text-xs text-muted-foreground",
          full && "font-medium text-destructive",
        )}
      >
        {count}
      </span>
    </div>
  );
}

export function TextArea({ className, ...textarea }: ComponentProps<"textarea">) {
  return (
    <textarea
      className={cn(
        "scrollbar-slim block w-full resize-y rounded-lg border bg-card px-3 py-2 text-sm leading-relaxed transition-[border-color,box-shadow] outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/30",
        className,
      )}
      {...textarea}
    />
  );
}

export function FieldError({ id, problem }: { id: string; problem: string | undefined }) {
  if (!problem) return null;
  return (
    <p id={id} className="text-xs text-destructive">
      {problem}
    </p>
  );
}
