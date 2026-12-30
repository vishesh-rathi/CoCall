"use client";

import { type ReactNode, useState } from "react";

import { BusyButton } from "@/components/common/BusyButton";
import { ConfirmContent } from "@/components/common/ConfirmContent";
import { AlertDialogCancel } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { OUTSIDE_THE_PURGE } from "@/lib/trash";

type Props = {
  /** "Move this Material to the Trash?" */
  title: string;
  /** What moving it to the Trash does, and how to restore it. */
  description: ReactNode;
  /** What is purged at once ("pricing.pdf", "This meeting and everything stored for it"). */
  purged: string;
  /** Anything else purging does, said before it can't be undone. */
  purgeNote?: string;
  /** Why the last try failed, for a dialog kept open to try again. */
  error?: string | null;
  onTrash: () => Promise<void>;
  onPurge: () => Promise<void>;
};

/**
 * The inside of a delete dialog (ADR 0014): Move to Trash, or Delete permanently, which skips the
 * Trash and so asks once more, as strongly as the Trash's own. The dialog stays open until it's
 * done; closing it starts over at the first step.
 */
export function ConfirmDelete({
  title,
  description,
  purged,
  purgeNote,
  error,
  onTrash,
  onPurge,
}: Props) {
  const [purging, setPurging] = useState(false);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    try {
      await action();
    } finally {
      setBusy(false);
    }
  }

  if (purging) {
    return (
      <ConfirmContent
        title="Delete permanently?"
        description={
          <>
            {purged} is purged for good now, without going to the Trash. It can&apos;t be restored
            or undone. {purgeNote && `${purgeNote} `}
            {OUTSIDE_THE_PURGE}
          </>
        }
        error={error}
      >
        <Button variant="outline" disabled={busy} onClick={() => setPurging(false)}>
          Back
        </Button>
        <BusyButton
          variant="destructive"
          busy={busy}
          busyLabel="Deleting…"
          onClick={() => void run(onPurge)}
        >
          Delete permanently
        </BusyButton>
      </ConfirmContent>
    );
  }

  return (
    <ConfirmContent
      title={title}
      description={description}
      error={error}
      footerClassName="sm:justify-between"
    >
      <Button
        variant="ghost"
        className="text-destructive hover:bg-destructive/10 hover:text-destructive"
        disabled={busy}
        onClick={() => setPurging(true)}
      >
        Delete permanently…
      </Button>
      <div className="flex flex-col-reverse gap-2 sm:flex-row">
        <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
        <BusyButton
          variant="destructive"
          busy={busy}
          busyLabel="Moving…"
          onClick={() => void run(onTrash)}
        >
          Move to Trash
        </BusyButton>
      </div>
    </ConfirmContent>
  );
}
