"use client";

import { CheckIcon, UploadIcon, XIcon } from "lucide-react";
import { useRef, useState } from "react";

import { BusyButton } from "@/components/common/BusyButton";
import { ConfirmContent } from "@/components/common/ConfirmContent";
import { FileInput } from "@/components/common/FileInput";
import { AlertDialog, AlertDialogCancel } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import type { DeckTheme, DeckThemeLook, DeckThemes } from "@/lib/api";
import { allThemes, DEFAULT_THEME, fontStack, THEME_FILE_TYPES } from "@/lib/deckThemes";
import { cn } from "@/lib/utils";

type Props = {
  id: string;
  /** Null while they're being listed. */
  themes: DeckThemes | null;
  /** Lists them again; given only after listing them failed. */
  onRetry?: () => void;
  value: string;
  onChange: (key: string) => void;
  /** The Theme kept from `file`, or null when it can't be one (the form says why). */
  onUpload: (file: File) => Promise<DeckTheme | null>;
  /** Whether it was taken off the list (the form says why not). */
  onRemove: (theme: DeckTheme) => Promise<boolean>;
};

/**
 * The look a Deck is laid out in (ADR 0022): each Theme as a small cover slide in its own
 * colours and heading font, with a glimpse of a chart in its palette; an uploaded Theme as the
 * picture of its first slide where its file had one. One's own come first, then the Presets,
 * then a tile to upload another, which is chosen as soon as it's read. A radio group, so arrow
 * keys move the choice.
 */
export function ThemePicker({ id, themes, onRetry, value, onChange, onUpload, onRemove }: Props) {
  const picker = useRef<HTMLInputElement>(null);
  const [reading, setReading] = useState(false);
  const [arrived, setArrived] = useState<string | null>(null);
  const [removing, setRemoving] = useState<DeckTheme | null>(null);
  const [busy, setBusy] = useState(false);
  const offered = themes ? allThemes(themes) : [];
  const chosen = offered.find((t) => t.key === value);

  async function handleFile(file: File) {
    setReading(true);
    const kept = await onUpload(file);
    setReading(false);
    if (kept) {
      setArrived(kept.key);
      onChange(kept.key);
    }
  }

  return (
    <fieldset aria-describedby={`${id}-chosen`}>
      <legend className="mb-1.5 text-xs font-medium text-muted-foreground">Theme</legend>
      {themes === null && onRetry ? (
        <Button type="button" variant="outline" size="sm" className="bg-card" onClick={onRetry}>
          Try again
        </Button>
      ) : themes === null ? (
        <div className="grid grid-cols-3 gap-2.5 sm:grid-cols-5" aria-label="Loading themes">
          {Array.from({ length: 5 }, (_, at) => (
            <Skeleton key={at} className="aspect-video w-full rounded-md" />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-3 gap-x-2.5 gap-y-2 sm:grid-cols-5">
          {offered.map((theme) => (
            <ThemeTile
              key={theme.key}
              name={id}
              theme={theme}
              checked={theme.key === value}
              arrived={theme.key === arrived}
              onChoose={() => onChange(theme.key)}
              onRemove={theme.uploaded ? () => setRemoving(theme) : undefined}
            />
          ))}
          <div>
            <FileInput
              ref={picker}
              accept={THEME_FILE_TYPES}
              aria-label="Upload a theme"
              onPick={handleFile}
              disabled={reading}
            />
            <button
              type="button"
              disabled={reading}
              onClick={() => picker.current?.click()}
              aria-describedby={`${id}-upload-hint`}
              className="flex aspect-video w-full flex-col items-center justify-center gap-1 rounded-md border border-dashed bg-card text-muted-foreground transition-colors outline-none hover:border-ring hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/40 disabled:cursor-progress"
            >
              {reading ? <Spinner className="size-4" /> : <UploadIcon className="size-4" />}
              <span className="text-[11px] font-medium">{reading ? "Reading…" : "Upload"}</span>
            </button>
            <p className="mt-1 truncate text-center text-xs text-muted-foreground">Your own</p>
          </div>
        </div>
      )}
      <ChosenLine id={`${id}-chosen`} theme={chosen} />
      <p id={`${id}-upload-hint`} className="sr-only">
        A PowerPoint deck or template, .pptx or .potx: CoCall uses its slide master, colours and
        fonts.
      </p>
      <AlertDialog open={removing !== null} onOpenChange={(open) => !open && setRemoving(null)}>
        {removing && (
          <ConfirmContent
            title={`Remove “${removing.name}” from your themes?`}
            description="Decks already made in it keep it, and their revisions too. You can upload it again any time."
          >
            <AlertDialogCancel disabled={busy}>Keep it</AlertDialogCancel>
            <BusyButton
              variant="destructive"
              busy={busy}
              onClick={async () => {
                setBusy(true);
                const removed = await onRemove(removing);
                setBusy(false);
                if (removed && removing.key === value) onChange(DEFAULT_THEME);
                setRemoving(null);
              }}
            >
              Remove
            </BusyButton>
          </ConfirmContent>
        )}
      </AlertDialog>
    </fieldset>
  );
}

type TileProps = {
  name: string;
  theme: DeckTheme;
  checked: boolean;
  /** Just uploaded: it pops in. */
  arrived: boolean;
  onChoose: () => void;
  onRemove?: () => void;
};

function ThemeTile({ name, theme, checked, arrived, onChoose, onRemove }: TileProps) {
  return (
    <div className={cn("group relative min-w-0", arrived && "motion-safe:animate-pop")}>
      <label className="block cursor-pointer">
        <input
          type="radio"
          name={name}
          value={theme.key}
          checked={checked}
          onChange={onChoose}
          aria-label={theme.name}
          className="peer sr-only"
        />
        <span
          className={cn(
            "relative block aspect-video overflow-hidden rounded-md shadow-xs ring-1 ring-black/10 transition-[transform,box-shadow] duration-200 dark:ring-white/15",
            "group-hover:shadow-md motion-safe:group-hover:-translate-y-0.5",
            "peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50",
            checked && "ring-2 ring-primary ring-offset-2 ring-offset-background dark:ring-primary",
          )}
        >
          {theme.thumbnail ? (
            // eslint-disable-next-line @next/next/no-img-element -- a data: URL, nothing to optimise
            <img src={theme.thumbnail} alt="" className="size-full object-cover" />
          ) : (
            <Swatch look={theme.look} />
          )}
          {checked && (
            <span className="absolute top-1 right-1 flex size-4 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-sm motion-safe:animate-pop">
              <CheckIcon className="size-2.5" strokeWidth={3} aria-hidden="true" />
            </span>
          )}
        </span>
        <span
          className={cn(
            "mt-1 block truncate text-center text-xs",
            checked ? "font-medium text-foreground" : "text-muted-foreground",
          )}
        >
          {theme.name}
        </span>
      </label>
      {onRemove && (
        <Button
          type="button"
          variant="secondary"
          size="icon-xs"
          aria-label={`Remove the theme ${theme.name}`}
          onClick={onRemove}
          className="absolute -top-1.5 -left-1.5 size-5 rounded-full opacity-0 shadow-sm transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 focus-visible:opacity-100 [@media(hover:none)]:opacity-100"
        >
          <XIcon className="size-3" />
        </Button>
      )}
    </div>
  );
}

const BARS = [0.45, 0.75, 0.55, 0.9];

/**
 * A Theme drawn small: its cover, an accent rule and "Aa" in its heading font, and a content
 * slide peeking in with a column chart in its palette.
 */
function Swatch({ look }: { look: DeckThemeLook }) {
  return (
    <span
      aria-hidden="true"
      className="absolute inset-0 block"
      style={{ backgroundColor: look.cover }}
    >
      <span className="absolute top-[18%] left-[10%] block">
        <span className="block h-[2px] w-3 rounded-full" style={{ backgroundColor: look.accent }} />
        <span
          className="mt-1.5 block text-[15px] leading-[1.1] font-bold"
          style={{ color: look.on_cover, fontFamily: fontStack(look.heading_font) }}
        >
          Aa
        </span>
      </span>
      <span
        className="absolute right-0 bottom-0 flex h-[52%] w-[52%] items-end gap-[3px] rounded-tl-[3px] px-[9%] pt-[10%] pb-[11%] shadow-[-1px_-1px_3px_rgb(0_0_0/0.18)]"
        style={{ backgroundColor: look.background }}
      >
        {BARS.map((height, at) => (
          <span
            key={at}
            className="block flex-1 rounded-t-[1px]"
            style={{
              height: `${height * 100}%`,
              backgroundColor: look.series[at % look.series.length],
            }}
          />
        ))}
      </span>
    </span>
  );
}

/** The chosen Theme in a line: its name in its own heading font, what it suits and its fonts. */
function ChosenLine({ id, theme }: { id: string; theme: DeckTheme | undefined }) {
  if (!theme) return <p id={id} className="mt-1.5 h-4" />;
  const { heading_font: heading, body_font: body } = theme.look;
  const fonts = heading === body ? heading : `${heading} and ${body}`;
  return (
    <p
      id={id}
      className="mt-1.5 text-xs text-muted-foreground motion-safe:animate-rise"
      key={theme.key}
    >
      <span
        className="text-[13px] font-semibold text-foreground"
        style={{ fontFamily: fontStack(heading) }}
      >
        {theme.name}
      </span>
      {theme.uploaded
        ? ` · Your theme: its own cover and section slides, set in ${fonts}.`
        : ` · ${theme.blurb}. Set in ${fonts}; palette from ${theme.credit}.`}
    </p>
  );
}
