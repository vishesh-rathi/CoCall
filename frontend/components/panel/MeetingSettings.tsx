"use client";

import { Trash2Icon, UserPlusIcon, UsersIcon, XIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { AppShell } from "@/components/shell/AppShell";
import { BackLink } from "@/components/shell/BackLink";
import { BusyButton } from "@/components/common/BusyButton";
import { ConfirmDelete } from "@/components/common/ConfirmDelete";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { PageHeader } from "@/components/shell/PageHeader";
import { SpeakerAvatar } from "@/components/common/SpeakerAvatar";
import { AlertDialog, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  addDelegate,
  deleteMeeting,
  getMeeting,
  type Meeting,
  removeDelegate,
  setClientName,
  setWebChecks,
} from "@/lib/api";
import { PLATFORM_LABELS } from "@/lib/meeting";
import { keepReading } from "@/lib/reading";
import { formatIstMinute } from "@/lib/time";
import { PURGE_NOTICE } from "@/lib/trash";
import { useApiErrors } from "@/hooks/useApiErrors";
import { cn } from "@/lib/utils";

export function MeetingSettings({ meetingId }: { meetingId: string }) {
  const router = useRouter();
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const { error, reportRead, attempt } = useApiErrors();

  useEffect(
    () =>
      keepReading({
        source: "meeting",
        read: () => getMeeting(meetingId),
        onRead: setMeeting,
        report: reportRead,
      }).stop,
    [meetingId, reportRead],
  );

  const change = (action: () => Promise<Meeting>) =>
    attempt(async () => setMeeting(await action()));

  async function handleDelete(permanently: boolean) {
    await deleteMeeting(meetingId, permanently);
    router.replace("/");
  }

  const isOwner = meeting?.role === "owner";
  return (
    <AppShell>
      <main className="mx-auto w-full max-w-2xl flex-1 space-y-8 px-4 pt-5 pb-20 sm:px-6 sm:pt-7">
        <BackLink href={`/meetings/${meetingId}`}>Back to Transcript</BackLink>
        <PageHeader
          title="Meeting settings"
          description={
            meeting && (
              <span className="block truncate">
                {PLATFORM_LABELS[meeting.platform]} · {formatIstMinute(meeting.created_at)}
              </span>
            )
          }
        />
        {error && <ErrorAlert>{error}</ErrorAlert>}
        {meeting && (
          <>
            <Delegates
              delegates={meeting.delegates}
              canChange={isOwner}
              onAdd={(email) => change(() => addDelegate(meetingId, email))}
              onRemove={(email) => change(() => removeDelegate(meetingId, email))}
            />
            <WebChecks
              on={meeting.web_checks}
              clientName={meeting.client_name ?? ""}
              canChange={isOwner}
              onChange={(on) => change(() => setWebChecks(meetingId, on))}
              onRename={(name) => change(() => setClientName(meetingId, name))}
            />
            {isOwner ? (
              <DeleteMeeting onDelete={handleDelete} />
            ) : (
              <p className="text-sm text-muted-foreground">
                Only the Owner can change Delegates, Web checks or the client company, or delete
                this meeting.
              </p>
            )}
          </>
        )}
      </main>
    </AppShell>
  );
}

function Section({
  id,
  title,
  description,
  children,
  tone = "default",
}: {
  id: string;
  title: string;
  description: string;
  children: ReactNode;
  tone?: "default" | "danger";
}) {
  return (
    <section
      aria-labelledby={id}
      className={cn(
        "surface overflow-hidden rounded-2xl",
        tone === "danger" &&
          "shadow-[0_0_0_1px_color-mix(in_oklch,var(--destructive)_30%,transparent)]",
      )}
    >
      <div className="space-y-1 p-5 pb-4 sm:p-6 sm:pb-5">
        <h2 id={id} className="font-display text-base font-semibold tracking-[-0.015em]">
          {title}
        </h2>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      {children}
    </section>
  );
}

type DelegatesProps = {
  delegates: string[];
  canChange: boolean;
  onAdd: (email: string) => Promise<boolean>;
  onRemove: (email: string) => Promise<boolean>;
};

function Delegates({ delegates, canChange, onAdd, onRemove }: DelegatesProps) {
  const [email, setEmail] = useState("");
  const [adding, setAdding] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  const shown = useRef(delegates.length);

  // A Delegate just added joins the end of the list, which may be scrolled out of sight.
  useEffect(() => {
    if (delegates.length > shown.current && list.current) {
      list.current.scrollTop = list.current.scrollHeight;
    }
    shown.current = delegates.length;
  }, [delegates.length]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAdding(true);
    const added = await onAdd(email.trim());
    setAdding(false);
    if (added) setEmail("");
  }

  return (
    <Section
      id="delegates-heading"
      title="Delegates"
      description="Delegates sign in with their email and see what you see here: the Transcript, Corrections, Materials and Artifacts. A colleague who sends CoCall to this call is added here. Only you can change these settings or delete the meeting."
    >
      <div className="border-t px-5 py-2 sm:px-6">
        {delegates.length === 0 ? (
          <p className="flex items-center gap-2.5 py-4 text-sm text-muted-foreground">
            <UsersIcon className="size-4" aria-hidden="true" />
            No Delegates yet. Only you can see this meeting.
          </p>
        ) : (
          // Five rows fit; from the sixth the list scrolls, half a row peeking to show there's more.
          <ul
            ref={list}
            aria-labelledby="delegates-heading"
            className="scrollbar-slim max-h-[19.5rem] divide-y overflow-y-auto overscroll-contain"
          >
            {delegates.map((delegate) => (
              <li key={delegate} className="flex items-center gap-3 py-3">
                <SpeakerAvatar name={delegate} />
                <span className="min-w-0 flex-1 truncate text-sm">{delegate}</span>
                {canChange && (
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`Remove ${delegate}`}
                    onClick={() => onRemove(delegate)}
                    className="text-muted-foreground"
                  >
                    <XIcon />
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      {canChange && (
        <form onSubmit={handleSubmit} className="space-y-2 border-t bg-faint p-5 sm:px-6">
          <Label htmlFor="delegate-email">Delegate email</Label>
          <div className="flex gap-2">
            <Input
              id="delegate-email"
              type="email"
              required
              placeholder="colleague@company.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              className="h-10 rounded-[0.625rem] bg-card px-3"
            />
            <BusyButton
              type="submit"
              busy={adding}
              icon={UserPlusIcon}
              className="h-10 rounded-[0.625rem] px-3.5"
            >
              Add
            </BusyButton>
          </div>
        </form>
      )}
    </Section>
  );
}

function WebChecks({
  on,
  clientName,
  canChange,
  onChange,
  onRename,
}: {
  on: boolean;
  clientName: string;
  canChange: boolean;
  onChange: (on: boolean) => Promise<boolean>;
  onRename: (name: string) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState(clientName);
  const [saving, setSaving] = useState(false);
  const changed = draft.trim() !== clientName;

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    await onRename(draft.trim());
    setSaving(false);
  }

  return (
    <Section
      id="web-checks-heading"
      title="Web checks"
      description="Claims about public facts are also checked against Trusted Sources on the web, and CoCall may look up a public fact to answer a question, saying so first. Searches name only the fact: never a figure said, a name, or anything from your Materials or the Transcript."
    >
      <div className="flex items-center justify-between gap-4 border-t px-5 py-4 sm:px-6">
        <Label htmlFor="web-checks">Check Claims and look things up on the web</Label>
        <Switch
          id="web-checks"
          checked={on}
          disabled={!canChange}
          onCheckedChange={(checked) => void onChange(checked)}
        />
      </div>
      <form
        onSubmit={(event) => void handleSave(event)}
        className="space-y-2 border-t px-5 py-4 sm:px-6"
      >
        <Label htmlFor="client-name">Client company</Label>
        <div className="flex gap-2">
          <Input
            id="client-name"
            maxLength={200}
            placeholder="None named"
            value={draft}
            disabled={!canChange}
            onChange={(event) => setDraft(event.target.value)}
            aria-describedby="client-name-description"
          />
          {canChange && (
            <BusyButton type="submit" variant="outline" busy={saving} disabled={!changed}>
              Save
            </BusyButton>
          )}
        </div>
        <p id="client-name-description" className="text-xs text-muted-foreground">
          The company this call is with. Web searches never carry its name.
        </p>
      </form>
    </Section>
  );
}

/** `onDelete` leaves the page when it succeeds; if it throws, the dialog stays open to say why. */
function DeleteMeeting({ onDelete }: { onDelete: (permanently: boolean) => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const { error, setError, attempt } = useApiErrors();

  function handleOpenChange(next: boolean) {
    setError(null);
    setOpen(next);
  }

  async function run(permanently: boolean) {
    if (await attempt(() => onDelete(permanently))) setOpen(false);
  }

  return (
    <Section
      id="delete-heading"
      title="Delete meeting"
      description="Moves the meeting, its Transcript and everything stored for it to your Trash, or deletes it permanently."
      tone="danger"
    >
      <div className="flex justify-end border-t border-destructive/20 bg-destructive/[0.03] px-5 py-3 sm:px-6">
        <AlertDialog open={open} onOpenChange={handleOpenChange}>
          <AlertDialogTrigger asChild>
            <Button variant="destructive">
              <Trash2Icon data-icon="inline-start" />
              Delete meeting
            </Button>
          </AlertDialogTrigger>
          {open && (
            <ConfirmDelete
              title="Move this meeting to the Trash?"
              description={`The meeting, its Transcript and everything stored for it leave every answer and search at once. If CoCall is still in the call, it leaves first. You can restore it from the Trash on the Meetings page. ${PURGE_NOTICE}`}
              purged="The meeting, its Transcript and everything stored for it"
              purgeNote="If CoCall is still in the call, it leaves first."
              error={error}
              onTrash={() => run(false)}
              onPurge={() => run(true)}
            />
          )}
        </AlertDialog>
      </div>
    </Section>
  );
}
