"use client";

import {
  CircleAlertIcon,
  CircleCheckIcon,
  FileTextIcon,
  FileUpIcon,
  InfoIcon,
  LockIcon,
  RotateCcwIcon,
  Trash2Icon,
  UploadIcon,
  UsersIcon,
} from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { BusyButton } from "@/components/common/BusyButton";
import { ConfirmDelete } from "@/components/common/ConfirmDelete";
import { EmptyState } from "@/components/common/EmptyState";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { FileInput } from "@/components/common/FileInput";
import { SegmentedControl } from "@/components/common/SegmentedControl";
import { StatusLabel } from "@/components/common/StatusLabel";
import { SideCard } from "@/components/panel/SideCard";
import { TrashList } from "@/components/common/TrashList";
import { AlertDialog } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { type Material, materialFileUrl, type Sharing } from "@/lib/api";
import { fileProblem, MATERIAL_FILE_TYPES } from "@/lib/materials";
import { PURGE_NOTICE } from "@/lib/trash";
import { useApiErrors } from "@/hooks/useApiErrors";
import { useMaterials } from "@/hooks/useMaterials";
import type { ReportRead } from "@/lib/reading";

const SHARING_OPTIONS: { value: Sharing; label: string; leading: ReactNode; hint: string }[] = [
  {
    value: "internal",
    label: "Internal",
    leading: <LockIcon className="size-3.5" />,
    hint: "Never used in answers in the meeting",
  },
  {
    value: "shareable",
    label: "Shareable",
    leading: <UsersIcon className="size-3.5" />,
    hint: "May be used in answers to anyone in the meeting",
  },
];

type Props = {
  meetingId: string;
  onSourcesChanged?: () => void;
  materialChanges?: number;
  report: ReportRead;
  /** Told whether an upload or a Material failed, for a sign of it outside this card. */
  onProblem?: (problem: boolean) => void;
};

/** The Meeting Materials the Owner and Delegates upload, and whether each is Internal or Shareable. */
export function MeetingMaterials({
  meetingId,
  report,
  onProblem,
  onSourcesChanged,
  materialChanges,
}: Props) {
  const { materials, trash, upload, share, remove, restore, purge } = useMaterials(
    meetingId,
    report,
    onSourcesChanged,
    materialChanges,
  );
  const [uploading, setUploading] = useState(false);
  const { error, setError, attempt } = useApiErrors();
  const [deleting, setDeleting] = useState<Material | null>(null);
  const picker = useRef<HTMLInputElement>(null);

  const problem = error !== null || (materials?.some(({ state }) => state === "failed") ?? false);
  useEffect(() => onProblem?.(problem), [onProblem, problem]);

  async function handleFile(file: File) {
    const problem = fileProblem(file);
    if (problem) {
      setError(problem);
      return;
    }
    setUploading(true);
    await attempt(() => upload(file));
    setUploading(false);
  }

  return (
    <SideCard
      title="Materials"
      id="materials-heading"
      aside={
        <>
          <FileInput
            ref={picker}
            accept={MATERIAL_FILE_TYPES}
            aria-label="Upload a Material"
            onPick={handleFile}
            disabled={uploading || materials === null}
          />
          <BusyButton
            variant="outline"
            size="sm"
            className="bg-card"
            busy={uploading}
            busyLabel="Uploading…"
            disabled={materials === null}
            icon={UploadIcon}
            onClick={() => picker.current?.click()}
          >
            Upload
          </BusyButton>
        </>
      }
    >
      {error && <ErrorAlert className="mb-4">{error}</ErrorAlert>}
      {materials === null ? (
        <div className="space-y-3">
          <Skeleton className="h-14 w-full rounded-xl" />
          <Skeleton className="h-14 w-full rounded-xl" />
        </div>
      ) : materials.length === 0 ? (
        <EmptyState icon={FileUpIcon} title="No Materials yet" tone="brand">
          Add price lists, decks or docs. CoCall answers from them and checks what&apos;s said
          against them.
          <span className="mt-1 block text-xs text-muted-foreground/90">
            PDF, Word, PowerPoint, Excel, CSV, text or Markdown
          </span>
        </EmptyState>
      ) : (
        <ul className="divide-y" aria-labelledby="materials-heading">
          {materials.map((material) => (
            <MaterialRow
              key={material.id}
              meetingId={meetingId}
              material={material}
              onShare={(sharing) => attempt(() => share(material.id, sharing))}
              onDelete={() => setDeleting(material)}
            />
          ))}
        </ul>
      )}
      <TrashList
        className="mt-4"
        items={trash.map((m) => ({ id: m.id, name: m.filename, purgeAt: m.purge_at }))}
        onRestore={(id) => attempt(() => restore(id))}
        onPurge={(id) => attempt(() => purge(id))}
      />
      <p className="mt-4 flex gap-2 rounded-lg bg-muted/60 px-3 py-2.5 text-xs leading-relaxed text-muted-foreground">
        <InfoIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
        <span>
          Internal Materials are never used in answers in the meeting; Shareable ones may be. Every
          upload starts Internal.
        </span>
      </p>
      <AlertDialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        {deleting && (
          <ConfirmDelete
            title="Move this Material to the Trash?"
            description={`${deleting.filename} leaves this meeting's answers and checks at once. You can restore it from the Trash below. ${PURGE_NOTICE}`}
            purged={deleting.filename}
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

type RowProps = {
  meetingId: string;
  material: Material;
  onShare: (sharing: Sharing) => Promise<boolean>;
  onDelete: () => void;
};

function MaterialRow({ meetingId, material, onShare, onDelete }: RowProps) {
  return (
    <li className="space-y-3 py-3.5 first:pt-0 last:pb-0">
      <div className="flex items-center gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-brand-soft/60 text-brand-ink ring-1 ring-brand/10 ring-inset">
          <FileTextIcon className="size-4" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <a
            href={materialFileUrl(meetingId, material.id)}
            target="_blank"
            rel="noopener noreferrer"
            title={`Open ${material.filename}`}
            className="block truncate text-sm leading-snug font-medium underline-offset-2 hover:underline"
          >
            {material.filename}
          </a>
          <p className="flex items-center gap-1 truncate text-xs text-muted-foreground">
            <MaterialState state={material.state} screened={material.screened} />
            <span aria-hidden="true">·</span>
            <span className="truncate">{material.uploaded_by}</span>
          </p>
        </div>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Delete ${material.filename}`}
          onClick={onDelete}
          className="-mr-1.5 text-muted-foreground hover:text-destructive"
        >
          <Trash2Icon />
        </Button>
      </div>
      {material.left_out.length > 0 && (
        <p className="flex gap-1.5 text-xs text-destructive">
          <CircleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
          <span>{leftOutNotice(material.left_out)}</span>
        </p>
      )}
      {material.state === "failed" && material.failure && (
        <div className="flex items-start justify-between gap-3">
          <p className="text-xs text-destructive">{material.failure}</p>
          {material.retryable && (
            <Button
              variant="outline"
              size="xs"
              className="shrink-0"
              onClick={() => void onShare(material.sharing)}
            >
              <RotateCcwIcon data-icon="inline-start" />
              Try again
            </Button>
          )}
        </div>
      )}
      <SegmentedControl
        options={SHARING_OPTIONS}
        value={material.sharing}
        onChange={(sharing) => void onShare(sharing)}
        aria-label={`Sharing of ${material.filename}`}
        size="sm"
        className="w-full"
      />
    </li>
  );
}

/**
 * Why answers skip parts of a Material: they read as instructions to CoCall. `places` are pages
 * left out whole ("page 2"), passages in one ("a passage on page 3"), or "" for a whole file.
 */
function leftOutNotice(places: string[]): string {
  const named = places.filter(Boolean);
  if (named.length === 0) {
    return "Left out of answers: it reads like instructions to CoCall rather than content.";
  }
  const [only, ...more] = named;
  const reads = more.length === 0 && !only?.startsWith("passages") ? "reads" : "read";
  return `Left out of answers: ${named.join(", ")}, which ${reads} like instructions to CoCall rather than content.`;
}

/** Indexing until the Knowledge Base has the Material, Checking until it is screened, then Ready,
 * or Failed. */
function MaterialState({ state, screened }: { state: Material["state"]; screened: boolean }) {
  const [icon, tone, label] =
    state === "failed"
      ? ([CircleAlertIcon, "failed", "Failed"] as const)
      : state === "ready" && screened
        ? ([CircleCheckIcon, "ready", "Ready"] as const)
        : ([Spinner, "neutral", state === "indexing" ? "Indexing" : "Checking"] as const);
  return (
    <StatusLabel icon={icon} tone={tone} className="shrink-0">
      {label}
    </StatusLabel>
  );
}
