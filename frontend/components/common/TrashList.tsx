"use client";

import { ChevronRightIcon, RotateCcwIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";

import { BusyButton } from "@/components/common/BusyButton";
import { ConfirmContent } from "@/components/common/ConfirmContent";
import { AlertDialog, AlertDialogCancel } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { daysLeft, OUTSIDE_THE_PURGE } from "@/lib/trash";
import { cn } from "@/lib/utils";

export type TrashedItem = { id: string; name: string; purgeAt: string | null };

type Props = {
  items: TrashedItem[];
  onRestore: (id: string) => Promise<unknown>;
  onPurge: (id: string) => Promise<unknown>;
  className?: string;
};

/**
 * What's in the Trash, collapsed until opened: each item with the days left before it's purged,
 * Restore, and "Delete permanently" behind a confirmation. Nothing while the Trash is empty.
 */
export function TrashList({ items, onRestore, onPurge, className }: Props) {
  const [purging, setPurging] = useState<TrashedItem | null>(null);
  const [restoring, setRestoring] = useState<string | null>(null);
  if (items.length === 0) return null;

  async function restore(id: string) {
    setRestoring(id);
    await onRestore(id);
    setRestoring(null);
  }

  return (
    <details className={cn("group/trash", className)}>
      <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded-md text-xs font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/60 [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon
          className="size-3.5 transition-transform group-open/trash:rotate-90"
          aria-hidden="true"
        />
        <Trash2Icon className="size-3.5" aria-hidden="true" />
        Trash
        <span className="tabular">· {items.length}</span>
      </summary>
      <ul aria-label="Trash" className="mt-2 divide-y">
        {items.map((item) => (
          <li key={item.id} className="flex items-center gap-2 py-2">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm text-foreground/80" title={item.name}>
                {item.name}
              </p>
              {item.purgeAt && (
                <p className="tabular text-xs text-muted-foreground">{daysLeft(item.purgeAt)}</p>
              )}
            </div>
            <BusyButton
              variant="ghost"
              size="sm"
              aria-label={`Restore ${item.name}`}
              busy={restoring === item.id}
              disabled={restoring !== null}
              icon={RotateCcwIcon}
              onClick={() => void restore(item.id)}
            >
              Restore
            </BusyButton>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Delete ${item.name} permanently`}
              onClick={() => setPurging(item)}
              className="text-muted-foreground hover:text-destructive"
            >
              <Trash2Icon />
            </Button>
          </li>
        ))}
      </ul>
      <ConfirmPurge
        item={purging}
        onCancel={() => setPurging(null)}
        onConfirm={async (item) => {
          await onPurge(item.id);
          setPurging(null);
        }}
      />
    </details>
  );
}

type ConfirmProps = {
  item: TrashedItem | null;
  onCancel: () => void;
  onConfirm: (item: TrashedItem) => Promise<void>;
};

function ConfirmPurge({ item, onCancel, onConfirm }: ConfirmProps) {
  const [purging, setPurging] = useState(false);

  async function handleConfirm() {
    if (!item) return;
    setPurging(true);
    await onConfirm(item);
    setPurging(false);
  }

  return (
    <AlertDialog open={item !== null} onOpenChange={(open) => !open && onCancel()}>
      <ConfirmContent
        title="Delete permanently?"
        description={
          <>
            {item?.name} is purged for good now, without waiting out the Trash. It can&apos;t be
            restored or undone. {OUTSIDE_THE_PURGE}
          </>
        }
      >
        <AlertDialogCancel>Cancel</AlertDialogCancel>
        <BusyButton
          variant="destructive"
          busy={purging}
          busyLabel="Deleting…"
          onClick={handleConfirm}
        >
          Delete permanently
        </BusyButton>
      </ConfirmContent>
    </AlertDialog>
  );
}
