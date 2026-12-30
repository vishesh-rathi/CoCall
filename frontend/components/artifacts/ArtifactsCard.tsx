"use client";

import { FileTextIcon, PlusIcon } from "lucide-react";
import { useEffect, useState } from "react";

import { AiNote } from "@/components/common/AiNote";
import { ConfirmContent } from "@/components/common/ConfirmContent";
import { ConfirmDelete } from "@/components/common/ConfirmDelete";
import { EmptyState } from "@/components/common/EmptyState";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { TrashList } from "@/components/common/TrashList";
import { SideCard } from "@/components/panel/SideCard";
import { AlertDialog, AlertDialogCancel } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { type Artifact, readOutline } from "@/lib/api";
import { artifactName, inProgress, outlineFileProblem } from "@/lib/artifacts";
import { themeFileProblem } from "@/lib/deckThemes";
import type { ReportRead } from "@/lib/reading";
import { PURGE_NOTICE } from "@/lib/trash";
import { cn } from "@/lib/utils";
import { useApiErrors } from "@/hooks/useApiErrors";
import { useArtifacts } from "@/hooks/useArtifacts";
import { useDeckThemes } from "@/hooks/useDeckThemes";
import { ArtifactItem } from "@/components/artifacts/ArtifactItem";
import { CreateArtifactForm } from "@/components/artifacts/CreateArtifactForm";

/** How many Artifacts the meeting has, and whether one is being written: for the tab's badge. */
export type ArtifactsSummary = { count: number; writing: boolean };

type Props = {
  meetingId: string;
  /** Artifacts pushed over the live websocket, by id (`useLiveTranscript`). */
  live: Record<string, Artifact>;
  /** Refresh on subscription and whenever a cited Material may have changed. */
  sourceRevision: number;
  report: ReportRead;
  onSummary?: (summary: ArtifactsSummary) => void;
};

/**
 * Documents, spreadsheets and decks CoCall writes from the meeting for the Owner and Delegates
 * (ADR 0019, ADR 0021): a compact
 * list, one row each with its status and Download, opening to its Versions and Revise; New opens
 * the Create Artifact form in a dialog, so the list stays short however many there are.
 */
export function ArtifactsCard({ meetingId, live, sourceRevision, report, onSummary }: Props) {
  const { artifacts, trash, create, revise, remove, restore, purge } = useArtifacts(
    meetingId,
    live,
    sourceRevision,
    report,
  );
  const deckThemes = useDeckThemes();
  const { error, setError, handleError, attempt } = useApiErrors();
  const [creating, setCreating] = useState(false);
  /** Whether anything was typed in the New Artifact form, and closing it is being confirmed. */
  const [typed, setTyped] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const [deleting, setDeleting] = useState<Artifact | null>(null);
  const [wide, setWide] = useState(false);
  const writing = useSummary(artifacts, onSummary);

  function loadThemes() {
    setError(null);
    deckThemes.load().catch(handleError);
  }

  function closeForm() {
    setCreating(false);
    setTyped(false);
    setDiscarding(false);
    setError(null);
    setWide(false);
  }

  /** What `read` makes of a picked file, or null, saying why, when there's a `problem` with it. */
  async function readPicked<T>(problem: string | null, read: () => Promise<T>): Promise<T | null> {
    setError(problem);
    if (problem) return null;
    try {
      return await read();
    } catch (failure) {
      handleError(failure);
      return null;
    }
  }

  return (
    <SideCard
      title="Artifacts"
      id="artifacts-heading"
      aside={
        <Button size="sm" onClick={() => setCreating(true)}>
          <PlusIcon data-icon="inline-start" />
          New
        </Button>
      }
    >
      {error && !creating && <ErrorAlert className="mb-4">{error}</ErrorAlert>}
      <ArtifactList
        meetingId={meetingId}
        artifacts={artifacts}
        writing={writing}
        onRevise={(id, change) => attempt(() => revise(id, change))}
        onDelete={setDeleting}
      />
      <TrashList
        className="mt-4"
        items={trash.map((a) => ({ id: a.id, name: artifactName(a), purgeAt: a.purge_at }))}
        onRestore={(id) => attempt(() => restore(id))}
        onPurge={(id) => attempt(() => purge(id))}
      />
      <AiNote className="mt-4">
        CoCall writes these with AI from what you tick. Check every flagged figure, and anything
        important, before you send one.
      </AiNote>
      <Dialog
        open={creating}
        onOpenChange={(open) => {
          if (open) setCreating(true);
          else if (typed) setDiscarding(true);
          else closeForm();
        }}
      >
        <DialogContent
          className={cn("transition-[max-width] duration-200", wide && "max-w-2xl")}
          // A stray click outside would throw away what was typed.
          onInteractOutside={(event) => event.preventDefault()}
        >
          <DialogHeader>
            <DialogTitle>New Artifact</DialogTitle>
            <DialogDescription>
              CoCall writes it from what you tick. It appears in the list as soon as you create it.
            </DialogDescription>
          </DialogHeader>
          {error && <ErrorAlert>{error}</ErrorAlert>}
          <div onChange={() => setTyped(true)}>
            <CreateArtifactForm
              writing={writing}
              onKindChange={(kind) => {
                setWide(kind !== "document");
                if (kind === "deck") loadThemes();
              }}
              onReadOutline={(file) =>
                readPicked(outlineFileProblem(file), () => readOutline(meetingId, file))
              }
              themes={deckThemes.themes}
              onRetryThemes={deckThemes.failed ? loadThemes : undefined}
              onUploadTheme={(file) =>
                readPicked(themeFileProblem(file), () => deckThemes.upload(file))
              }
              onRemoveTheme={(theme) => attempt(() => deckThemes.remove(theme.key))}
              onCreate={async (request) => {
                const created = await attempt(() => create(request));
                if (created) closeForm();
              }}
            />
          </div>
          <AlertDialog open={discarding} onOpenChange={setDiscarding}>
            <ConfirmContent
              title="Discard this Artifact?"
              description="What you typed for it will be lost."
            >
              <AlertDialogCancel>Keep editing</AlertDialogCancel>
              <Button variant="destructive" onClick={closeForm}>
                Discard
              </Button>
            </ConfirmContent>
          </AlertDialog>
        </DialogContent>
      </Dialog>
      <AlertDialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        {deleting && (
          <ConfirmDelete
            title="Move this Artifact to the Trash?"
            description={`${artifactName(deleting)} and all its versions leave this meeting. You can restore them from the Trash below. ${PURGE_NOTICE}`}
            purged={artifactName(deleting)}
            onTrash={async () => {
              await attempt(() => remove(deleting.id));
              setDeleting(null);
            }}
            onPurge={async () => {
              await attempt(() => purge(deleting.id));
              setDeleting(null);
            }}
          />
        )}
      </AlertDialog>
    </SideCard>
  );
}

/** Reports the summary as it changes; whether an Artifact is being written. */
function useSummary(artifacts: Artifact[] | null, onSummary: Props["onSummary"]) {
  const writing = artifacts?.some(inProgress) ?? false;
  const count = artifacts?.length ?? 0;
  useEffect(() => {
    onSummary?.({ count, writing });
  }, [onSummary, count, writing]);
  return writing;
}

type ListProps = {
  meetingId: string;
  /** Null until listed. */
  artifacts: Artifact[] | null;
  writing: boolean;
  onRevise: (id: string, change: string) => Promise<boolean>;
  onDelete: (artifact: Artifact) => void;
};

/** The rows, one of them open at most. */
function ArtifactList({ meetingId, artifacts, writing, onRevise, onDelete }: ListProps) {
  const [opened, setOpened] = useState<string | null>(null);
  const [revising, setRevising] = useState<string | null>(null);

  if (artifacts === null) {
    return (
      <div className="space-y-2">
        <Skeleton className="h-12 w-full rounded-lg" />
        <Skeleton className="h-12 w-full rounded-lg" />
      </div>
    );
  }
  if (artifacts.length === 0) {
    return (
      <EmptyState icon={FileTextIcon} title="No Artifacts yet" tone="brand">
        Ask CoCall for a recap, proposal, deck or spreadsheet, made from this meeting.
      </EmptyState>
    );
  }
  return (
    <ul aria-label="Artifacts" className="-mx-2 space-y-0.5">
      {artifacts.map((artifact) => (
        <ArtifactItem
          key={artifact.id}
          meetingId={meetingId}
          artifact={artifact}
          writing={writing}
          open={opened === artifact.id}
          revising={revising === artifact.id}
          onToggle={() => {
            setOpened((current) => (current === artifact.id ? null : artifact.id));
            setRevising(null);
          }}
          onStartRevising={() => {
            setOpened(artifact.id);
            setRevising(artifact.id);
          }}
          // A late reply closes its own box only, not one opened since.
          onStopRevising={() =>
            setRevising((current) => (current === artifact.id ? null : current))
          }
          onRevise={(change) => onRevise(artifact.id, change)}
          onDelete={() => onDelete(artifact)}
        />
      ))}
    </ul>
  );
}
