"use client";

import { FileTextIcon, ShieldAlertIcon, SparklesIcon, UploadIcon, XIcon } from "lucide-react";
import { type FormEvent, type ReactNode, useId, useRef, useState } from "react";

import { ColumnsEditor } from "@/components/artifacts/ColumnsEditor";
import { CountedLabel, TextArea } from "@/components/artifacts/Fields";
import { ThemePicker } from "@/components/artifacts/ThemePicker";
import { BusyButton } from "@/components/common/BusyButton";
import { FileInput } from "@/components/common/FileInput";
import { SegmentedControl } from "@/components/common/SegmentedControl";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import type {
  ArtifactColumn,
  ArtifactKind,
  ArtifactLength,
  ArtifactRequest,
  ArtifactSource,
  DeckOutline,
  DeckTheme,
  DeckThemes,
} from "@/lib/api";
import {
  lengthsFor,
  MAX_OUTLINE_SLIDES,
  MAX_REQUEST_CHARS,
  OUTLINE_FILE_TYPES,
  REVIEW_INK,
} from "@/lib/artifacts";
import { DEFAULT_THEME, startingTheme, THEME_STORAGE_KEY } from "@/lib/deckThemes";
import { cn } from "@/lib/utils";
import { useStored } from "@/hooks/useStored";

const KINDS: { value: ArtifactKind; label: string }[] = [
  { value: "document", label: "Document" },
  { value: "spreadsheet", label: "Spreadsheet" },
  { value: "deck", label: "Deck" },
];

const SOURCES: { value: ArtifactSource; label: string }[] = [
  { value: "transcript", label: "Transcript so far" },
  { value: "shareable", label: "Shareable Materials" },
  { value: "internal", label: "Internal Materials" },
];

type FormProps = {
  /** Another Artifact of this meeting is being written: one at a time. */
  writing: boolean;
  onCreate: (request: ArtifactRequest) => Promise<void>;
  /** The Outline read from a file, or null when it can't be one (the card says why). */
  onReadOutline: (file: File) => Promise<DeckOutline | null>;
  onKindChange: (kind: ArtifactKind) => void;
  /** The Deck Themes on offer; null until listed. */
  themes: DeckThemes | null;
  /** The Theme kept from a file, or null when it can't be one (the card says why). */
  onUploadTheme: (file: File) => Promise<DeckTheme | null>;
  onRemoveTheme: (theme: DeckTheme) => Promise<boolean>;
};

const PLACEHOLDERS: Record<ArtifactKind, string> = {
  document: "A follow-up recap for the client, with the pricing we agreed and next steps",
  spreadsheet: "A comparison of the plans we discussed, with each plan's monthly cost",
  deck: "A proposal deck for the client: where they are today, our plan, pricing and next steps",
};

/** What to make, how long, and from what: the inside of the New Artifact dialog. */
export function CreateArtifactForm({
  writing,
  onCreate,
  onReadOutline,
  onKindChange,
  themes,
  onUploadTheme,
  onRemoveTheme,
}: FormProps) {
  const id = useId();
  const [kind, setKind] = useState<ArtifactKind>("document");
  const [columns, setColumns] = useState<ArtifactColumn[]>([]);
  const [outline, setOutline] = useState<DeckOutline | null>(null);
  // The Theme last chosen in this browser starts the next Deck, while it's still on offer.
  const [remembered, remember] = useStored(THEME_STORAGE_KEY);
  const [picked, setPicked] = useState<string | null>(null);
  const theme = picked ?? (themes ? startingTheme(themes, remembered) : DEFAULT_THEME);
  const sheet = kind === "spreadsheet";
  const deck = kind === "deck";
  const lengths = lengthsFor(kind);
  const [request, setRequest] = useState("");
  const [length, setLength] = useState<ArtifactLength>("standard");
  const [sources, setSources] = useState<ReadonlySet<ArtifactSource>>(
    new Set(["transcript", "shareable"]),
  );
  // Files being read: an Outline or Theme picked just now must not be left out of the request.
  const [reading, setReading] = useState(0);
  const [sending, setSending] = useState(false);
  const asked = request.trim();
  const problem =
    asked.length === 0
      ? "Say what it should be."
      : sheet && columns.length === 0
        ? "Add at least one column."
        : sources.size === 0
          ? "Tick at least one thing to use."
          : null;
  const canCreate = problem === null && !sending && !writing && !(deck && reading > 0);

  function toggle(source: ArtifactSource, on: boolean) {
    setSources((current) => {
      const next = new Set(current);
      if (on) next.add(source);
      else next.delete(source);
      return next;
    });
  }

  async function whileReading<T>(read: Promise<T>): Promise<T> {
    setReading((count) => count + 1);
    try {
      return await read;
    } finally {
      setReading((count) => count - 1);
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!canCreate) return;
    setSending(true);
    const used = SOURCES.map((s) => s.value).filter((s) => sources.has(s));
    await onCreate(
      kind === "spreadsheet"
        ? { kind, request: asked, sources: used, columns }
        : kind === "deck"
          ? outline
            ? { kind, request: asked, sources: used, outline, theme }
            : { kind, request: asked, length, sources: used, theme }
          : { kind, request: asked, length, sources: used },
    );
    setSending(false);
  }

  return (
    <form onSubmit={handleSubmit} aria-label="Create Artifact" className="space-y-5">
      <Field label="Type" id={`${id}-kind`}>
        <SegmentedControl
          options={KINDS}
          value={kind}
          onChange={(next) => {
            setKind(next);
            onKindChange(next);
          }}
          aria-labelledby={`${id}-kind`}
          size="sm"
          className="w-full"
        />
      </Field>
      <div className="space-y-1.5">
        <CountedLabel
          htmlFor={`${id}-request`}
          count={`${request.length}/${MAX_REQUEST_CHARS}`}
          full={request.length >= MAX_REQUEST_CHARS}
        >
          What should it be?
        </CountedLabel>
        <TextArea
          id={`${id}-request`}
          rows={4}
          maxLength={MAX_REQUEST_CHARS}
          value={request}
          autoFocus
          onChange={(event) => setRequest(event.target.value)}
          placeholder={PLACEHOLDERS[kind]}
        />
      </div>
      {deck && (
        <ThemePicker
          id={`${id}-theme`}
          themes={themes}
          value={theme}
          onChange={(key) => {
            setPicked(key);
            remember(key);
          }}
          onUpload={(file) => whileReading(onUploadTheme(file))}
          onRemove={onRemoveTheme}
        />
      )}
      {deck && (
        <OutlinePicker
          id={`${id}-outline`}
          outline={outline}
          onRead={(file) => whileReading(onReadOutline(file))}
          onChange={setOutline}
        />
      )}
      {sheet ? (
        <ColumnsEditor columns={columns} onChange={setColumns} />
      ) : (
        !(deck && outline) && (
          <Field label="Length" id={`${id}-length`}>
            <SegmentedControl
              options={lengths}
              value={length}
              onChange={setLength}
              aria-labelledby={`${id}-length`}
              size="sm"
              className="w-full"
            />
            <p className="mt-1.5 text-xs text-muted-foreground">
              {lengths.find((l) => l.value === length)?.ceiling}
            </p>
          </Field>
        )
      )}
      <fieldset className="space-y-2">
        <legend className="mb-2 text-xs font-medium text-muted-foreground">Use</legend>
        {SOURCES.map((source) => (
          <div key={source.value} className="flex items-center gap-2.5">
            <Checkbox
              id={`${id}-${source.value}`}
              checked={sources.has(source.value)}
              onCheckedChange={(checked) => toggle(source.value, checked === true)}
            />
            <Label htmlFor={`${id}-${source.value}`} className="font-normal">
              {source.label}
            </Label>
          </div>
        ))}
        {sources.has("internal") && (
          <p className={cn("flex items-start gap-1.5 text-xs", REVIEW_INK)}>
            <ShieldAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
            Internal Materials may end up in the {kind}. Review it before you send it to anyone.
          </p>
        )}
      </fieldset>
      <div className="space-y-2">
        <BusyButton
          type="submit"
          className="w-full"
          busy={sending}
          busyLabel="Creating…"
          disabled={!canCreate}
          icon={SparklesIcon}
        >
          Create
        </BusyButton>
        {writing ? (
          <p className="text-center text-xs text-muted-foreground">
            CoCall is writing one for this meeting. Create opens again once it&apos;s done.
          </p>
        ) : (
          problem &&
          (request.length > 0 || (sheet && columns.length > 0)) && (
            <p className="text-center text-xs text-muted-foreground">{problem}</p>
          )
        )}
      </div>
    </form>
  );
}

type OutlineProps = {
  id: string;
  outline: DeckOutline | null;
  onRead: (file: File) => Promise<DeckOutline | null>;
  onChange: (outline: DeckOutline | null) => void;
};

/**
 * A Deck's optional Outline (ADR 0021): a file saying which slides it has, in what order. Read
 * as soon as it's picked, so a file that can't be one is refused before Create.
 */
function OutlinePicker({ id, outline, onRead, onChange }: OutlineProps) {
  const picker = useRef<HTMLInputElement>(null);
  const [reading, setReading] = useState(false);

  async function handleFile(file: File) {
    setReading(true);
    const read = await onRead(file);
    setReading(false);
    if (read) onChange(read);
  }

  return (
    <Field label="Outline (optional)" id={id}>
      {outline ? (
        <div className="flex items-center gap-2 rounded-lg border bg-card py-1.5 pr-1.5 pl-3 text-sm">
          <FileTextIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="min-w-0 flex-1 truncate">{outline.filename}</span>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label={`Remove the Outline ${outline.filename}`}
            onClick={() => onChange(null)}
          >
            <XIcon />
          </Button>
        </div>
      ) : (
        <>
          <FileInput
            ref={picker}
            accept={OUTLINE_FILE_TYPES}
            aria-label="Upload an Outline"
            onPick={handleFile}
            disabled={reading}
          />
          <BusyButton
            type="button"
            variant="outline"
            size="sm"
            className="w-full bg-card"
            aria-describedby={`${id}-hint`}
            busy={reading}
            busyLabel="Reading…"
            icon={UploadIcon}
            onClick={() => picker.current?.click()}
          >
            Upload an Outline
          </BusyButton>
        </>
      )}
      <p id={`${id}-hint`} className="mt-1.5 text-xs text-muted-foreground">
        {outline
          ? `The Outline sets the slides, up to ${MAX_OUTLINE_SLIDES}.`
          : "Which slides, in what order: a Word, PDF, PowerPoint, text or Markdown file."}
      </p>
    </Field>
  );
}

function Field({ label, id, children }: { label: string; id: string; children: ReactNode }) {
  return (
    <div>
      <p id={id} className="mb-1.5 text-xs font-medium text-muted-foreground">
        {label}
      </p>
      {children}
    </div>
  );
}
