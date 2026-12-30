import { CircleAlertIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { cn } from "@/lib/utils";

/** A failure as a sentence; `action`, if any, is what the user can do about it, at the end. */
export function ErrorAlert({
  children,
  className,
  action,
}: {
  children: ReactNode;
  className?: string;
  action?: ReactNode;
}) {
  return (
    <Alert
      variant="destructive"
      className={cn(
        "animate-rise rounded-xl border-destructive/25 bg-destructive/[0.06] px-3.5 py-3",
        "has-data-[slot=alert-action]:pr-28",
        className,
      )}
    >
      <CircleAlertIcon />
      <AlertDescription>{children}</AlertDescription>
      {action && (
        <div data-slot="alert-action" className="absolute top-1/2 right-2.5 -translate-y-1/2">
          {action}
        </div>
      )}
    </Alert>
  );
}
