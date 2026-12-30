import type { LucideIcon } from "lucide-react";
import type { ComponentProps } from "react";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";

type Props = Omit<ComponentProps<typeof Button>, "asChild"> & {
  busy: boolean;
  /** Said in place of `children` while busy; the same words without it. */
  busyLabel?: string;
  icon?: LucideIcon;
};

/** A button that spins, and can't be pressed again, while what it started is under way. */
export function BusyButton({ busy, busyLabel, icon: Icon, disabled, children, ...button }: Props) {
  return (
    <Button disabled={busy || disabled} {...button}>
      {busy ? <Spinner data-icon="inline-start" /> : Icon && <Icon data-icon="inline-start" />}
      {(busy && busyLabel) || children}
    </Button>
  );
}
