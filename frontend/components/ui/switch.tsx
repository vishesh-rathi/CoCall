"use client";

import * as React from "react";
import { cn } from "cn";
import { Switch as SwitchPrimitive } from "radix-ui";

/*
 * A white thumb on a solid track in both themes, so on and off read at a glance:
 * the on track is the brand orange, the off track a tinted neutral with a hairline
 * edge that holds its shape on cream and on near-black alike.
 */
function Switch({
  className,
  size = "default",
  ...props
}: React.ComponentProps<typeof SwitchPrimitive.Root> & {
  size?: "sm" | "default";
}) {
  return (
    <SwitchPrimitive.Root
      data-slot="switch"
      data-size={size}
      className={cn(
        "peer group/switch relative inline-flex shrink-0 cursor-pointer items-center rounded-full p-[2px] outline-none",
        "transition-[background-color,box-shadow] duration-200 ease-out",
        "after:absolute after:-inset-x-3 after:-inset-y-2",
        "data-[size=default]:h-[22px] data-[size=default]:w-[40px] data-[size=sm]:h-4 data-[size=sm]:w-7",
        "data-unchecked:bg-foreground/[0.2] data-unchecked:shadow-[inset_0_0_0_1px_color-mix(in_oklch,var(--foreground)_10%,transparent)] data-unchecked:enabled:hover:bg-foreground/[0.27]",
        "dark:data-unchecked:bg-white/[0.13] dark:data-unchecked:shadow-[inset_0_0_0_1px_rgb(255_255_255/0.06)] dark:data-unchecked:enabled:hover:bg-white/[0.18]",
        "data-checked:bg-primary data-checked:shadow-[inset_0_1px_2px_rgb(0_0_0/0.14)] data-checked:enabled:hover:bg-[color-mix(in_oklch,var(--primary)_92%,var(--foreground))]",
        "focus-visible:ring-3 focus-visible:ring-ring/45 focus-visible:ring-offset-2 focus-visible:ring-offset-background",
        "aria-invalid:ring-3 aria-invalid:ring-destructive/25",
        "data-disabled:cursor-not-allowed data-disabled:opacity-50",
        className,
      )}
      {...props}
    >
      <SwitchPrimitive.Thumb
        data-slot="switch-thumb"
        className={cn(
          "pointer-events-none block rounded-full bg-white",
          "shadow-[0_1px_2px_rgb(0_0_0/0.18),0_2px_6px_-1px_rgb(0_0_0/0.14),0_0_0_0.5px_rgb(0_0_0/0.06)]",
          "transition-transform duration-200 ease-[cubic-bezier(0.34,1.4,0.64,1)] motion-reduce:transition-none",
          "group-data-[size=default]/switch:size-[18px] group-data-[size=sm]/switch:size-3",
          "group-data-[size=default]/switch:data-checked:translate-x-[18px] group-data-[size=sm]/switch:data-checked:translate-x-3 data-unchecked:translate-x-0",
        )}
      />
    </SwitchPrimitive.Root>
  );
}

export { Switch };
