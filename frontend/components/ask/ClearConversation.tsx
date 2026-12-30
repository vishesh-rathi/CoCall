"use client";

import { Trash2Icon } from "lucide-react";
import { useState } from "react";

import { BusyButton } from "@/components/common/BusyButton";
import { ConfirmContent } from "@/components/common/ConfirmContent";
import { AlertDialog, AlertDialogCancel, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { messageOf } from "@/lib/api";

export function ClearConversation({
  disabled,
  onClear,
}: {
  disabled: boolean;
  onClear: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleConfirm() {
    setClearing(true);
    setError(null);
    try {
      await onClear();
      setOpen(false);
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setClearing(false);
    }
  }

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setError(null);
      }}
    >
      <AlertDialogTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          disabled={disabled}
          className="shrink-0 text-muted-foreground hover:text-foreground"
        >
          <Trash2Icon data-icon="inline-start" />
          Clear chat
        </Button>
      </AlertDialogTrigger>
      <ConfirmContent
        title="Clear this conversation?"
        description="Your questions and CoCall's answers in this meeting are deleted, and the next question starts afresh. Nobody else's conversation is affected. This can't be undone."
        error={error}
      >
        <AlertDialogCancel>Cancel</AlertDialogCancel>
        <BusyButton
          variant="destructive"
          busy={clearing}
          busyLabel="Clearing…"
          onClick={handleConfirm}
        >
          Clear conversation
        </BusyButton>
      </ConfirmContent>
    </AlertDialog>
  );
}
