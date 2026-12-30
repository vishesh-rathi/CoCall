import { CheckIcon, CopyIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** Copies something to the clipboard, ticking once it's copied (see `useClickToCopy`). */
export function CopyButton({
  label,
  copied,
  onCopy,
  size = "icon-xs",
  className,
}: {
  label: string;
  copied: boolean;
  onCopy: () => void;
  size?: "icon-xs" | "icon-sm";
  className?: string;
}) {
  return (
    <Button
      variant="ghost"
      size={size}
      aria-label={copied ? "Copied" : label}
      title={copied ? "Copied" : label}
      onClick={onCopy}
      className={cn("text-muted-foreground hover:text-foreground", className)}
    >
      {copied ? <CheckIcon className="animate-pop text-success" /> : <CopyIcon />}
    </Button>
  );
}
