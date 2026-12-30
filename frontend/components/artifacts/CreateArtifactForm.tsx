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
  artifactRequest,
  draftProblem,
  draftStarted,
  lengthsFor,
  MAX_OUTLINE_SLIDES,
  MAX_REQUEST_CHARS,
  OUTLINE_FILE_TYPES,
  REVIEW_INK,
  SOURCES,
} from "@/lib/artifacts";
import { DEFAULT_THEME, startingTheme, THEME_STORAGE_KEY } from "@/lib/deckThemes";
import { cn } from "@/lib/utils";
import { useStored } from "@/hooks/useStored";

const KINDS: { value: ArtifactKind; label: string }[] = [
  { value: "document", label: "Document" },
  { value: "spreadsheet", label: "Spreadsheet" },
  { value: "deck", label: "Deck" },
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
  /** Lists them again; given only after listing them failed. */
  onRetryThemes?: () => void;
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
  onRetryThemes,
  onUploadTheme,
  onRemoveTheme,
}: FormProps) {
  const id = useId();
  const [kind, setKind] = useState<ArtifactKind>("document");
  const [columns, setColumns] = useState<ArtifactColumn[]>([]);
  const [outline, setOutline] = useState<DeckOutline | null>(null);
  const [theme, chooseTheme] = useThemeChoice(themes);
  const sheet = kind === "spreadsheet";
  const deck = kind === "deck";
  const [request, setRequest] = useState("");
  const [length, setLength] = useState<ArtifactLength>("standard");
  const [sources, setSources] = useState<ReadonlySet<ArtifactSource>>(
    new Set(["transcript", "shareable"]),
  );
  const { reading, whileReading } = useReading();
  const [sending, setSending] = useState(false);
  const draft = { kind, request, sources, columns, outline, theme, length };
  const problem = draftProblem(draft);
  const canCreate = problem === null && !sending && !writing && !(deck && reading);
  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!canCreate) return;
    setSending(true);
    await onCreate(artifactRequest(draft));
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
          onRetry={onRetryThemes}
          value={theme}
          onChange={chooseTheme}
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
          <LengthField id={`${id}-length`} kind={kind} value={length} onChange={setLength} />
        )
      )}
      <SourcesFieldset id={id} kind={kind} sources={sources} onChange={setSources} />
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
        <CreateHint writing={writing} problem={problem} started={draftStarted(draft)} />
      </div>
    </form>
  );
}

/** The Theme of the next Deck, and choosing another. */
function useThemeChoice(themes: DeckThemes | null) {
  // The Theme last chosen in this browser starts the next Deck, while it's still on offer.
  const [remembered, remember] = useStored(THEME_STORAGE_KEY);
  const [picked, setPicked] = useState<string | null>(null);
  const theme = picked ?? (themes ? startingTheme(themes, remembered) : DEFAULT_THEME);
  function choose(key: string) {
    setPicked(key);
    remember(key);
  }
  return [theme, choose] as const;
}

/** Whether any file is still being read, among the reads passed to `whileReading`. */
function useReading() {
  const [count, setCount] = useState(0);
  async function whileReading<T>(read: Promise<T>): Promise<T> {
    setCount((reads) => reads + 1);
    try {
      return await read;
    } finally {
      setCount((reads) => reads - 1);
    }
  }
  return { reading: count > 0, whileReading };
}

type LengthProps = {
  id: string;
  kind: ArtifactKind;
  value: ArtifactLength;
  onChange: (length: ArtifactLength) => void;
};

function LengthField({ id, kind, value, onChange }: LengthProps) {
  const lengths = lengthsFor(kind);
  return (
    <Field label="Length" id={id}>
      <SegmentedControl
        options={lengths}
        value={value}
        onChange={onChange}
        aria-labelledby={id}
        size="sm"
        className="w-full"
      />
      <p className="mt-1.5 text-xs text-muted-foreground">
        {lengths.find((l) => l.value === value)?.ceiling}
      </p>
    </Field>
  );
}

type SourcesProps = {
  id: string;
  kind: ArtifactKind;
  sources: ReadonlySet<ArtifactSource>;
  onChange: (sources: ReadonlySet<ArtifactSource>) => void;
};

/** What it's written from, with a warning once that takes in Internal Materials. */
function SourcesFieldset({ id, kind, sources, onChange }: SourcesProps) {
  function toggle(source: ArtifactSource, on: boolean) {
    const next = new Set(sources);
    if (on) next.add(source);
    else next.delete(source);
    onChange(next);
  }

  return (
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
  );
}

type HintProps = {
  writing: boolean;
  problem: string | null;
  started: boolean;
};

/** Why Create isn't open. */
function CreateHint({ writing, problem, started }: HintProps) {
  const why = writing
    ? "CoCall is writing one for this meeting. Create opens again once it's done."
    : started && problem;
  return why ? <p className="text-center text-xs text-muted-foreground">{why}</p> : null;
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
