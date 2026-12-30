"use client";

import { ArrowRightIcon, Building2Icon, LinkIcon, MicIcon, ShieldCheckIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { type ClipboardEvent, type FormEvent, useEffect, useRef, useState } from "react";

import { ErrorAlert } from "@/components/common/ErrorAlert";
import { PlatformLogo } from "@/components/common/PlatformMark";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { joinMeeting, messageOf } from "@/lib/api";
import { PLATFORM_LABELS } from "@/lib/meeting";
import { callLinkIn, typedCallLink } from "@/lib/meetingLink";

const ALREADY_THERE =
  "CoCall is already in this call, so you're sharing the meeting of the person who sent it.";

const PLATFORMS = ["google_meet", "zoom", "teams"] as const;

// A join that goes through opens the meeting's page, so the Owner sees CoCall arrive there, unless
// they have gone to another page by then.
// A failed join is still a Meeting (recorded as failed): the list refreshes and the error shows.
export function JoinForm({ onAttempted }: { onAttempted: () => Promise<void> }) {
  const [url, setUrl] = useState("");
  const [voice, setVoice] = useState(true);
  const [client, setClient] = useState("");
  const router = useRouter();
  const [joining, setJoining] = useState(false);
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const onPage = useRef(false);
  useEffect(() => {
    onPage.current = true;
    return () => {
      onPage.current = false;
    };
  }, []);

  /** Pasting a whole invite leaves just its link. */
  function handlePaste(event: ClipboardEvent<HTMLInputElement>) {
    const text = event.clipboardData.getData("text").trim();
    const link = /\s/.test(text) ? callLinkIn(text) : null;
    if (link === null) return;
    event.preventDefault();
    setUrl(link);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setJoining(true);
    setError(null);
    try {
      const meeting = await joinMeeting(typedCallLink(url), voice, client.trim());
      if (!onPage.current) return;
      setUrl("");
      setClient("");
      setOpening(true);
      if (meeting.role === "delegate") toast.info(ALREADY_THERE);
      router.push(`/meetings/${encodeURIComponent(meeting.id)}`);
      return;
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setJoining(false);
    }
    await onAttempted();
  }

  const busy = joining || opening;

  return (
    <form
      onSubmit={handleSubmit}
      className="surface-raised relative overflow-hidden rounded-2xl p-4 sm:p-6"
    >
      <div className="pointer-events-none absolute -top-24 -right-24 size-64 rounded-full bg-[radial-gradient(closest-side,color-mix(in_oklch,var(--brand)_14%,transparent),transparent)]" />
      <div className="relative space-y-4">
        <div className="space-y-1">
          <h2 className="font-display text-lg font-semibold tracking-[-0.02em]">
            Send CoCall to a call
          </h2>
          <p className="text-[0.9375rem] text-muted-foreground">
            Paste the invite link. CoCall asks to join; admit it and it gets to work.
          </p>
        </div>
        <label htmlFor="meeting-link" className="sr-only">
          Meeting link
        </label>
        <div className="flex flex-col gap-2 rounded-xl border bg-background p-1.5 transition-[border-color,box-shadow] focus-within:border-ring focus-within:ring-4 focus-within:ring-ring/15 sm:flex-row sm:items-center dark:bg-input/20">
          <div className="flex min-w-0 flex-1 items-center gap-2.5 px-2.5">
            <LinkIcon className="size-4 shrink-0 text-brand-ink" aria-hidden="true" />
            <input
              id="meeting-link"
              type="text"
              inputMode="url"
              autoCapitalize="none"
              required
              autoComplete="off"
              spellCheck={false}
              placeholder="https://meet.google.com/abc-defg-hij"
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              onPaste={handlePaste}
              className="h-10 w-full min-w-0 bg-transparent text-[0.9375rem] outline-none placeholder:text-muted-foreground/90"
            />
          </div>
          <Button
            type="submit"
            disabled={busy}
            className="h-10 rounded-lg px-4 text-sm font-semibold"
          >
            {busy && <Spinner data-icon="inline-start" />}
            {opening ? "Opening meeting…" : joining ? "Joining…" : "Join with CoCall"}
            {!busy && (
              <ArrowRightIcon
                data-icon="inline-end"
                className="transition-transform duration-200 group-hover/button:translate-x-0.5"
              />
            )}
          </Button>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="join-client" className="flex items-center gap-1.5 text-sm font-medium">
            <Building2Icon className="size-3.5 text-brand-ink" aria-hidden="true" />
            Client company <span className="font-normal text-muted-foreground">(optional)</span>
          </Label>
          <Input
            id="join-client"
            autoComplete="organization"
            maxLength={200}
            placeholder="Acme Logistics"
            value={client}
            onChange={(event) => setClient(event.target.value)}
            aria-describedby="join-client-description"
          />
          <p id="join-client-description" className="text-[0.8125rem] text-muted-foreground">
            CoCall never puts this name in a web search.
          </p>
        </div>
        <div className="flex items-start justify-between gap-4 rounded-xl border bg-background/60 px-3.5 py-3 dark:bg-input/10">
          <div className="flex min-w-0 gap-2.5">
            <MicIcon className="mt-0.5 size-4 shrink-0 text-brand-ink" aria-hidden="true" />
            <div className="min-w-0 space-y-0.5">
              <Label htmlFor="join-voice" className="text-sm font-medium">
                Speak in the call
              </Label>
              <p id="join-voice-description" className="text-[0.8125rem] text-muted-foreground">
                Anyone can talk to CoCall by saying &ldquo;Hey CoCall&rdquo;. It answers, recaps and
                gives its view, and never reveals Internal Materials. It&apos;s an AI and can be
                wrong, and tells the call so.
              </p>
            </div>
          </div>
          <Switch
            id="join-voice"
            checked={voice}
            disabled={busy}
            aria-describedby="join-voice-description"
            onCheckedChange={setVoice}
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-[0.8125rem] text-muted-foreground">
          <div className="flex flex-wrap items-center gap-1.5">
            Works with
            {PLATFORMS.map((platform) => (
              <span
                key={platform}
                className="inline-flex h-6 items-center gap-1.5 rounded-full bg-card px-2 text-xs font-medium text-foreground/80 shadow-[inset_0_0_0_1px_var(--border)] dark:bg-white/[0.05]"
              >
                <PlatformLogo platform={platform} className="size-3.5 shrink-0" />
                {PLATFORM_LABELS[platform]}
              </span>
            ))}
          </div>
          <span className="inline-flex items-center gap-1.5">
            <ShieldCheckIcon className="size-4 text-success" aria-hidden="true" />
            CoCall tells everyone in the chat that it&apos;s transcribing
          </span>
        </div>
        {error && <ErrorAlert>{error}</ErrorAlert>}
      </div>
    </form>
  );
}
