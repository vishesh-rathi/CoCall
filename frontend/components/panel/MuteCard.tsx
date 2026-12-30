"use client";

import type { LucideIcon } from "lucide-react";
import { type ReactNode, useState } from "react";

import { BusyButton } from "@/components/common/BusyButton";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { SideCard } from "@/components/panel/SideCard";
import { useApiErrors } from "@/hooks/useApiErrors";
import { cn } from "@/lib/utils";

type Props = {
  title: string;
  id: string;
  /** What is muted, as the button names it. */
  what: string;
  /** Null until known. */
  muted: boolean | null;
  icon: LucideIcon;
  mutedIcon: LucideIcon;
  /** What it is doing now, in a word or two, and what that means. */
  label: string;
  detail: string;
  /** The colour of a dot beside the label, if it has one. */
  dot?: string;
  /** Mutes or unmutes it; if it throws, the card says why. */
  onToggle: () => Promise<void>;
  children?: ReactNode;
};

/** One of the ways CoCall answers in the call: what it is doing, and a button to mute it. */
export function MuteCard({
  title,
  id,
  what,
  muted,
  icon: OnIcon,
  mutedIcon: OffIcon,
  label,
  detail,
  dot,
  onToggle,
  children,
}: Props) {
  const [sending, setSending] = useState(false);
  const { error, attempt } = useApiErrors();

  async function toggle() {
    setSending(true);
    await attempt(onToggle);
    setSending(false);
  }

  return (
    <SideCard title={title} id={id}>
      <div className="space-y-4">
        <div className="flex items-start gap-3" role="status" aria-live="polite">
          <span
            className={cn(
              "mt-1 grid size-7 shrink-0 place-items-center rounded-full",
              muted ? "bg-muted" : "bg-brand-soft",
            )}
            aria-hidden="true"
          >
            {muted ? (
              <OffIcon className="size-3.5 text-muted-foreground" />
            ) : (
              <OnIcon className="size-3.5 text-brand-ink" />
            )}
          </span>
          <div className="min-w-0 space-y-0.5">
            <p className={cn("text-[0.9375rem] font-medium", dot && "flex items-center gap-2")}>
              {dot && <span className={cn("size-1.5 rounded-full", dot)} aria-hidden="true" />}
              {label}
            </p>
            <p className="text-[0.8125rem] text-muted-foreground">{detail}</p>
          </div>
        </div>
        <BusyButton
          variant="outline"
          className="w-full bg-card"
          busy={sending}
          disabled={muted === null}
          aria-pressed={muted ?? false}
          icon={muted ? OnIcon : OffIcon}
          onClick={() => void toggle()}
        >
          {`${muted ? "Unmute" : "Mute"} ${what}`}
        </BusyButton>
        {error && <ErrorAlert>{error}</ErrorAlert>}
        {children}
      </div>
    </SideCard>
  );
}
