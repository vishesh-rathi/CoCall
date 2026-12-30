"use client";

import {
  CircleAlertIcon,
  CircleCheckIcon,
  ClockIcon,
  DownloadIcon,
  EllipsisIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
  PencilLineIcon,
  PresentationIcon,
  ShieldAlertIcon,
  Trash2Icon,
  TriangleAlertIcon,
  UnlinkIcon,
} from "lucide-react";
import { type FormEvent, useId, useRef, useState } from "react";

import { TextArea } from "@/components/artifacts/Fields";
import { BusyButton } from "@/components/common/BusyButton";
import { type Status, StatusLabel } from "@/components/common/StatusLabel";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { type Artifact, artifactFileUrl, type ArtifactKind, type ArtifactVersion } from "@/lib/api";
import {
  artifactName,
  figuresToCheck,
  inProgress,
  INTERNAL_WARNING,
  MAX_REQUEST_CHARS,
  STATUS_LABELS,
  REVIEW_INK,
} from "@/lib/artifacts";
import { formatIstTime } from "@/lib/time";
import { cn } from "@/lib/utils";

type ItemProps = {
  meetingId: string;
  artifact: Artifact;
  writing: boolean;
  open: boolean;
  revising: boolean;
  onToggle: () => void;
  onStartRevising: () => void;
  onStopRevising: () => void;
  onRevise: (change: string) => Promise<boolean>;
  onDelete: () => void;
};

/**
 * One Artifact as a row: what it is, its latest Version's status, and Download; opened, its
 * request, every Version and Revise. Revise and Delete also sit in the row's menu.
 */
export function ArtifactItem({
  meetingId,
  artifact,
  writing,
  open,
  revising,
  onToggle,
  onStartRevising,
  onStopRevising,
  onRevise,
  onDelete,
}: ItemProps) {
  const id = useId();
  // Revise from the menu puts the cursor in the Revise box, not back on the menu's button.
  const toRevise = useRef(false);
  // Kept here, so it survives closing the row and a Revision someone else starts meanwhile.
  const [change, setChange] = useState("");
  const name = artifactName(artifact);
  const latest = artifact.versions[0]!;
  const ready = artifact.versions.find((version) => version.status === "ready");
  const figures = latest.status === "ready" ? latest.unsupported_figures : 0;
  return (
    <li className={cn("rounded-lg transition-colors", open && "bg-muted/45")}>
      <div className="group flex items-center gap-1 rounded-lg pr-1 transition-colors hover:bg-muted/60">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls={`${id}-details`}
          className="flex min-w-0 flex-1 items-center gap-2.5 rounded-lg py-2 pr-1 pl-2 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <ArtifactIcon status={latest.status} kind={artifact.kind} />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm leading-snug font-medium" title={name}>
              {name}
            </span>
            <span className="mt-0.5 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
              <VersionStatus status={latest.status} />
              <span aria-hidden="true">·</span>
              <span className="tabular">v{latest.number}</span>
              {figures > 0 && (
                <>
                  <span aria-hidden="true">·</span>
                  <span className={cn("truncate", REVIEW_INK)}>{figures} to check</span>
                </>
              )}
            </span>
          </span>
        </button>
        {ready && (
          <Button asChild variant="ghost" size="icon-sm" className="text-muted-foreground">
            <a
              href={artifactFileUrl(meetingId, artifact.id, ready.number)}
              aria-label={`Download v${ready.number} of ${name}`}
              title={`Download v${ready.number}`}
              download
            >
              <DownloadIcon />
            </a>
          </Button>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`More for ${name}`}
              className="text-muted-foreground"
            >
              <EllipsisIcon />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="end"
            className="w-40"
            onCloseAutoFocus={(event) => {
              if (!toRevise.current) return;
              toRevise.current = false;
              event.preventDefault();
              document.getElementById(`${id}-change`)?.focus();
            }}
          >
            <DropdownMenuItem
              disabled={!artifact.revisable || writing}
              onSelect={() => {
                toRevise.current = true;
                onStartRevising();
              }}
            >
              <PencilLineIcon />
              Revise
            </DropdownMenuItem>
            <DropdownMenuItem
              variant="destructive"
              disabled={inProgress(artifact)}
              onSelect={onDelete}
            >
              <Trash2Icon />
              Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      <div id={`${id}-details`} hidden={!open} className="space-y-3 px-2 pt-1 pb-3">
        {open && (
          <>
            <ArtifactDetails meetingId={meetingId} artifact={artifact} name={name} />
            {revising ? (
              <ReviseBox
                inputId={`${id}-change`}
                name={name}
                change={change}
                onChange={setChange}
                blocked={writing || !artifact.revisable}
                onRevise={onRevise}
                onClose={() => {
                  setChange("");
                  onStopRevising();
                }}
              />
            ) : (
              artifact.revisable && (
                <Button
                  variant="outline"
                  size="xs"
                  className="bg-card"
                  disabled={writing}
                  onClick={onStartRevising}
                >
                  <PencilLineIcon data-icon="inline-start" />
                  Revise
                </Button>
              )
            )}
          </>
        )}
      </div>
    </li>
  );
}

type DetailsProps = { meetingId: string; artifact: Artifact; name: string };

/** What was asked for, and every Version made of it. */
function ArtifactDetails({ meetingId, artifact, name }: DetailsProps) {
  const specifics = [
    ["Columns", artifact.columns.map((column) => column.name).join(" · ")],
    ["Outline", artifact.outline],
    ["Theme", artifact.theme?.name],
  ];
  return (
    <>
      <p className="text-xs leading-relaxed text-muted-foreground">
        <span className="text-foreground/80">{artifact.requested_by}</span> asked at{" "}
        <span className="tabular">{formatIstTime(artifact.created_at)}</span> for “
        {artifact.request}”
      </p>
      {specifics.map(
        ([label, value]) =>
          value && (
            <p key={label} className="text-xs leading-relaxed text-muted-foreground">
              <span className="text-foreground/80">{label}:</span> {value}
            </p>
          ),
      )}
      {artifact.sources.includes("internal") && (
        <p className={cn("flex items-center gap-1.5 text-xs font-medium", REVIEW_INK)}>
          <ShieldAlertIcon className="size-3.5 shrink-0" aria-hidden="true" />
          {INTERNAL_WARNING}
        </p>
      )}
      <ol aria-label={`Versions of ${name}`} className="space-y-1.5">
        {artifact.versions.map((version) => (
          <VersionRow
            key={version.number}
            meetingId={meetingId}
            artifactId={artifact.id}
            version={version}
            name={name}
          />
        ))}
      </ol>
    </>
  );
}

const ICONS: Record<ArtifactKind, typeof FileTextIcon> = {
  document: FileTextIcon,
  spreadsheet: FileSpreadsheetIcon,
  deck: PresentationIcon,
};

function ArtifactIcon({ status, kind }: { status: ArtifactVersion["status"]; kind: ArtifactKind }) {
  const Icon = ICONS[kind];
  return (
    <span
      aria-hidden="true"
      className={cn(
        "grid size-8 shrink-0 place-items-center rounded-md ring-1 ring-inset",
        status === "failed"
          ? "bg-destructive/10 text-destructive ring-destructive/15"
          : "bg-brand-soft/60 text-brand-ink ring-brand/10",
      )}
    >
      {status === "queued" || status === "writing" ? (
        <Spinner className="size-3.5" />
      ) : (
        <Icon className="size-4" />
      )}
    </span>
  );
}

type VersionProps = {
  meetingId: string;
  artifactId: string;
  version: ArtifactVersion;
  name: string;
};

function VersionRow({ meetingId, artifactId, version, name }: VersionProps) {
  const figures = figuresToCheck(version.unsupported_figures);
  return (
    <li className="rounded-md bg-card px-2.5 py-1.5 ring-1 ring-border/70">
      <div className="flex min-h-6 items-center gap-2">
        <span className="tabular text-xs font-semibold text-muted-foreground">
          v{version.number}
        </span>
        <VersionStatus status={version.status} />
        {version.status === "ready" && (
          <Button asChild variant="ghost" size="xs" className="-mr-1 ml-auto">
            <a
              href={artifactFileUrl(meetingId, artifactId, version.number)}
              aria-label={`Download v${version.number} of ${name}`}
              download
            >
              <DownloadIcon data-icon="inline-start" />
              Download
            </a>
          </Button>
        )}
      </div>
      {version.change && (
        <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">
          Revised: “{version.change}”
        </p>
      )}
      {version.status === "failed" && version.failure && (
        <p className="mt-0.5 text-xs text-destructive">{version.failure}</p>
      )}
      {figures && (
        <p className={cn("mt-0.5 flex items-center gap-1.5 text-xs", REVIEW_INK)}>
          <TriangleAlertIcon className="size-3.5 shrink-0" aria-hidden="true" />
          {figures}, flagged in the file
        </p>
      )}
      {version.drew_on_removed_material && (
        <p className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
          <UnlinkIcon className="size-3.5 shrink-0" aria-hidden="true" />
          Drew on a removed Material
        </p>
      )}
    </li>
  );
}

const STATUSES: Record<ArtifactVersion["status"], Status> = {
  queued: { icon: ClockIcon, tone: "neutral" },
  writing: { icon: Spinner, tone: "neutral" },
  ready: { icon: CircleCheckIcon, tone: "ready" },
  failed: { icon: CircleAlertIcon, tone: "failed" },
};

function VersionStatus({ status }: { status: ArtifactVersion["status"] }) {
  return (
    <StatusLabel {...STATUSES[status]} className="text-xs text-muted-foreground">
      {STATUS_LABELS[status]}
    </StatusLabel>
  );
}

type ReviseProps = {
  inputId: string;
  name: string;
  change: string;
  onChange: (change: string) => void;
  /** Whether it can't be revised just now, as an Artifact is being written. */
  blocked: boolean;
  onRevise: (change: string) => Promise<boolean>;
  onClose: () => void;
};

function ReviseBox({
  inputId: id,
  name,
  change,
  onChange,
  blocked,
  onRevise,
  onClose,
}: ReviseProps) {
  const [sending, setSending] = useState(false);
  const asked = change.trim();

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!asked || sending || blocked) return;
    setSending(true);
    const revised = await onRevise(asked);
    setSending(false);
    if (revised) onClose();
  }

  return (
    <form onSubmit={handleSubmit} aria-label={`Revise ${name}`} className="space-y-2">
      <Label htmlFor={id} className="text-xs text-muted-foreground">
        What should change?
      </Label>
      <TextArea
        id={id}
        rows={2}
        maxLength={MAX_REQUEST_CHARS}
        value={change}
        onChange={(event) => onChange(event.target.value)}
        placeholder="Shorter, and add the 10% annual discount"
        autoFocus
      />
      <div className="flex items-center justify-end gap-2">
        <Button type="button" variant="ghost" size="xs" onClick={onClose}>
          Cancel
        </Button>
        <BusyButton
          type="submit"
          size="xs"
          busy={sending}
          busyLabel="Revising…"
          disabled={!asked || blocked}
        >
          Revise
        </BusyButton>
      </div>
      <p className="text-xs text-muted-foreground">
        Makes a new version; the earlier ones stay as they are.
      </p>
    </form>
  );
}
