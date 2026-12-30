"use client";

import { EarOffIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { BusyButton } from "@/components/common/BusyButton";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { joinMeeting, type Meeting } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useApiErrors } from "@/hooks/useApiErrors";

/**
 * CoCall is in the call but no audio reaches it: why no more lines come, and what to do. The
 * Owner sends it again from here; a Delegate doing so would put an Agent of their own in the call.
 */
export function HearingNotice({ meeting, className }: { meeting: Meeting; className?: string }) {
  const router = useRouter();
  const { error, attempt } = useApiErrors();
  const [sending, setSending] = useState(false);
  const owner = meeting.role === "owner";

  async function sendAgain() {
    setSending(true);
    const sent = await attempt(async () => {
      const again = await joinMeeting(meeting.url, meeting.voice, meeting.client_name ?? "");
      router.push(`/meetings/${encodeURIComponent(again.id)}`);
    });
    // Once sent it stays busy until the new meeting opens, so it can't be sent twice.
    if (!sent) setSending(false);
  }

  return (
    <Alert
      role="status"
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2.5 rounded-xl border-warning/30 bg-warning/[0.07] px-3.5 py-3",
        className,
      )}
    >
      <EarOffIcon aria-hidden="true" className="size-4 shrink-0" />
      <AlertDescription className="min-w-0 flex-1 basis-64 text-foreground">
        The Transcript has stopped: no audio has reached CoCall for a while.{" "}
        {owner
          ? "If people are still talking, send CoCall again. It starts a new meeting, without this one's Materials; this one is kept."
          : "If people are still talking, ask the meeting's Owner to send CoCall again."}
        {error && <span className="mt-1 block text-destructive">{error}</span>}
      </AlertDescription>
      {owner && (
        <BusyButton
          variant="outline"
          size="sm"
          className="bg-card"
          busy={sending}
          busyLabel="Sending…"
          onClick={() => void sendAgain()}
        >
          Send again
        </BusyButton>
      )}
    </Alert>
  );
}
