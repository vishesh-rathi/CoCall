"use client";

import {
  BanknoteIcon,
  CalendarIcon,
  Columns3Icon,
  GripVerticalIcon,
  HashIcon,
  ListIcon,
  type LucideIcon,
  PercentIcon,
  PlusIcon,
  ToggleRightIcon,
  Trash2Icon,
  TypeIcon,
} from "lucide-react";
import { type FormEvent, type KeyboardEvent, useId, useRef, useState } from "react";

import { CountedLabel, FieldError, TextArea } from "@/components/artifacts/Fields";
import { OptionsInput } from "@/components/artifacts/OptionsInput";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { ArtifactColumn, ColumnType } from "@/lib/api";
import {
  COLUMN_LIMITS,
  COLUMN_TYPES,
  type ColumnField,
  columnProblems,
  columnTypeLabel,
  withOption,
} from "@/lib/artifacts";
import { cn } from "@/lib/utils";

const TYPE_ICONS: Record<ColumnType, LucideIcon> = {
  text: TypeIcon,
  number: HashIcon,
  currency: BanknoteIcon,
  percentage: PercentIcon,
  date: CalendarIcon,
  boolean: ToggleRightIcon,
  enum: ListIcon,
};

const EMPTY: ArtifactColumn = { name: "", type: "text", description: "", options: [] };

/** The table's tracks: handle, column, type, description, remove. */
const GRID = "grid grid-cols-[1.75rem_minmax(0,8.5rem)_6.75rem_minmax(0,1fr)_1.75rem] gap-x-3";

type Props = {
  columns: ArtifactColumn[];
  onChange: (columns: ArtifactColumn[]) => void;
};

/**
 * The columns a Spreadsheet should have, in order: each a name, a type and what it holds, an
 * Enum with its options. Added and edited in a dialog of their own; reordered by dragging a
 * row's handle, or with the arrow keys on it. CoCall works out which columns a formula computes.
 */
export function ColumnsEditor({ columns, onChange }: Props) {
  const id = useId();
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [dragged, setDragged] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const [announcement, setAnnouncement] = useState("");
  /** The row to focus once the dialog closes, when what opened it is gone. */
  const focusRow = useRef<number | null>(null);

  function save(column: ArtifactColumn) {
    // A first column removes the empty state's button; a new name remounts the row.
    const openerGone =
      editing === "new"
        ? columns.length === 0
        : columns[editing!]!.name.toLowerCase() !== column.name.toLowerCase();
    if (openerGone) focusRow.current = editing === "new" ? 0 : editing;
    onChange(
      editing === "new"
        ? [...columns, column]
        : columns.map((existing, at) => (at === editing ? column : existing)),
    );
    setAnnouncement(editing === "new" ? `${column.name} added.` : `${column.name} saved.`);
    setEditing(null);
  }

  function move(from: number, to: number) {
    if (to < 0 || to >= columns.length || from === to) return;
    const next = [...columns];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved!);
    onChange(next);
    setAnnouncement(`${moved!.name} moved to position ${to + 1} of ${columns.length}.`);
  }

  function remove(at: number) {
    const removed = columns[at]!;
    onChange(columns.filter((_, other) => other !== at));
    setAnnouncement(`${removed.name} removed.`);
  }

  function endDrag() {
    setDragged(null);
    setOver(null);
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2">
        <h3 id={`${id}-heading`} className="text-xs font-medium text-muted-foreground">
          Columns
        </h3>
        {columns.length > 0 && (
          <span className="tabular text-xs text-muted-foreground">
            {columns.length} {columns.length === 1 ? "column" : "columns"}
          </span>
        )}
      </div>
      <div className="overflow-hidden rounded-xl bg-card ring-1 ring-border">
        {columns.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-6 py-6 text-center">
            <span
              aria-hidden="true"
              className="grid size-9 place-items-center rounded-xl bg-brand-soft/60 text-brand-ink ring-1 ring-brand/10 ring-inset"
            >
              <Columns3Icon className="size-4.5" />
            </span>
            <div className="space-y-1">
              <p className="text-sm font-medium">No columns yet</p>
              <p className="max-w-sm text-xs leading-relaxed text-pretty text-muted-foreground">
                Add the columns the sheet should have, in order. CoCall fills a row for every item
                the call and Materials hold, and works out formulas where a column is calculated.
              </p>
            </div>
            <Button type="button" size="sm" className="mt-1" onClick={() => setEditing("new")}>
              <PlusIcon data-icon="inline-start" />
              Add column
            </Button>
          </div>
        ) : (
          <>
            <div
              aria-hidden="true"
              className={cn(
                GRID,
                "items-center border-b bg-muted/40 px-2 py-1.5 text-[0.6875rem] font-medium text-muted-foreground",
              )}
            >
              <span className="text-center">#</span>
              <span>Column</span>
              <span>Type</span>
              <span>Description</span>
              <span />
            </div>
            <ol aria-label="Columns" className="divide-y" onDragLeave={() => setOver(null)}>
              {columns.map((column, at) => (
                <ColumnRow
                  key={column.name.toLowerCase()}
                  editId={`${id}-edit-${at}`}
                  column={column}
                  position={at + 1}
                  count={columns.length}
                  dragging={dragged === at}
                  drop={
                    over !== at || dragged === null || dragged === at
                      ? null
                      : dragged > at
                        ? "before"
                        : "after"
                  }
                  onEdit={() => setEditing(at)}
                  onRemove={() => remove(at)}
                  onMove={(by) => move(at, at + by)}
                  onDragStart={() => setDragged(at)}
                  onDragOver={() => setOver(at)}
                  onDrop={() => {
                    if (dragged !== null) move(dragged, at);
                    endDrag();
                  }}
                  onDragEnd={endDrag}
                />
              ))}
            </ol>
            <div className="border-t">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setEditing("new")}
                className="h-9 w-full justify-start rounded-none px-3 text-muted-foreground hover:text-foreground"
              >
                <PlusIcon data-icon="inline-start" />
                Add column
              </Button>
            </div>
          </>
        )}
      </div>
      <p aria-live="polite" className="sr-only">
        {announcement}
      </p>
      <Dialog open={editing !== null} onOpenChange={(open) => !open && setEditing(null)}>
        {editing !== null && (
          <ColumnDialog
            initial={editing === "new" ? EMPTY : columns[editing]!}
            others={columns.filter((_, other) => other !== editing)}
            adding={editing === "new"}
            onSave={save}
            onCancel={() => setEditing(null)}
            onCloseAutoFocus={(event) => {
              if (focusRow.current === null) return;
              event.preventDefault();
              document.getElementById(`${id}-edit-${focusRow.current}`)?.focus();
              focusRow.current = null;
            }}
          />
        )}
      </Dialog>
    </section>
  );
}

type RowProps = {
  editId: string;
  column: ArtifactColumn;
  position: number;
  count: number;
  dragging: boolean;
  /** Where a dragged row would land, shown as a line. */
  drop: "before" | "after" | null;
  onEdit: () => void;
  onRemove: () => void;
  onMove: (by: number) => void;
  onDragStart: () => void;
  onDragOver: () => void;
  onDrop: () => void;
  onDragEnd: () => void;
};

function ColumnRow({
  editId,
  column,
  position,
  count,
  dragging,
  drop,
  onEdit,
  onRemove,
  onMove,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
}: RowProps) {
  const Icon = TYPE_ICONS[column.type];
  const shown = column.options.slice(0, 5);
  const more = column.options.length - shown.length;

  function onHandleKey(event: KeyboardEvent) {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    onMove(event.key === "ArrowUp" ? -1 : 1);
  }

  return (
    <li
      onDragOver={(event) => {
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        onDragOver();
      }}
      onDrop={(event) => {
        event.preventDefault();
        onDrop();
      }}
      className={cn(
        GRID,
        "group relative items-start px-2 py-2.5 transition-colors hover:bg-muted/40",
        dragging && "opacity-40",
        drop === "before" &&
          "before:absolute before:inset-x-2 before:-top-px before:h-0.5 before:rounded-full before:bg-ring",
        drop === "after" &&
          "after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-ring",
      )}
    >
      <button
        type="button"
        draggable
        aria-label={`Reorder ${column.name}, position ${position} of ${count}`}
        aria-keyshortcuts="ArrowUp ArrowDown"
        title="Drag, or use the arrow keys, to reorder"
        onDragStart={(event) => {
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/plain", column.name);
          onDragStart();
        }}
        onDragEnd={onDragEnd}
        onKeyDown={onHandleKey}
        className="tabular relative grid h-6 w-7 cursor-grab place-items-center rounded-md text-[0.6875rem] font-semibold text-muted-foreground outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 active:cursor-grabbing"
      >
        <span className="transition-opacity group-hover:opacity-0 [button:focus-visible>&]:opacity-0">
          {position}
        </span>
        <GripVerticalIcon
          aria-hidden="true"
          className="absolute size-3.5 opacity-0 transition-opacity group-hover:opacity-100 [button:focus-visible>&]:opacity-100"
        />
      </button>
      <button
        id={editId}
        type="button"
        onClick={onEdit}
        aria-label={`Edit ${column.name}`}
        title="Edit"
        className="col-span-3 grid grid-cols-subgrid items-start rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
      >
        <span className="truncate pt-0.5 text-sm font-medium" title={column.name}>
          {column.name}
        </span>
        <span className="pt-0.5">
          <span className="inline-flex max-w-full items-center gap-1 rounded-md bg-brand-soft/55 px-1.5 py-0.5 text-[0.6875rem] font-medium text-brand-ink ring-1 ring-brand/10 ring-inset">
            <Icon className="size-3 shrink-0" aria-hidden="true" />
            <span className="truncate">{columnTypeLabel(column.type)}</span>
          </span>
        </span>
        <span className="min-w-0 pt-px">
          <span className="line-clamp-2 text-xs leading-relaxed text-muted-foreground">
            {column.description}
          </span>
          {column.type === "enum" && (
            <span className="mt-1 flex flex-wrap gap-1">
              {shown.map((option) => (
                <span
                  key={option}
                  className="max-w-full truncate rounded bg-muted px-1.5 py-px text-[0.6875rem] text-foreground/80"
                >
                  {option}
                </span>
              ))}
              {more > 0 && (
                <span className="px-0.5 py-px text-[0.6875rem] text-muted-foreground">
                  +{more} more
                </span>
              )}
            </span>
          )}
        </span>
      </button>
      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        aria-label={`Remove ${column.name}`}
        title="Remove"
        onClick={onRemove}
        className="text-muted-foreground opacity-60 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 hover:text-destructive"
      >
        <Trash2Icon />
      </Button>
    </li>
  );
}

type DialogProps = {
  initial: ArtifactColumn;
  others: ArtifactColumn[];
  adding: boolean;
  onSave: (column: ArtifactColumn) => void;
  onCancel: () => void;
  onCloseAutoFocus: (event: Event) => void;
};

/** One column's fields, in a dialog over the New Artifact one. */
function ColumnDialog({
  initial,
  others,
  adding,
  onSave,
  onCancel,
  onCloseAutoFocus,
}: DialogProps) {
  const id = useId();
  const [column, setColumn] = useState(initial);
  const [option, setOption] = useState("");
  const [tried, setTried] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);
  const optionsRef = useRef<HTMLInputElement>(null);
  const descriptionRef = useRef<HTMLTextAreaElement>(null);
  // An option still being typed counts, rather than being lost on save.
  const ready: ArtifactColumn = {
    name: column.name.trim(),
    type: column.type,
    description: column.description.trim(),
    options: column.type === "enum" ? withOption(column.options, option) : [],
  };
  const problems = tried ? columnProblems(ready, others) : {};
  const label = adding ? "Add column" : "Edit column";

  function change(fields: Partial<ArtifactColumn>) {
    setColumn((current) => ({ ...current, ...fields }));
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    // React passes a portal's events up its tree: keep this one from the New Artifact form.
    event.stopPropagation();
    setTried(true);
    const found = columnProblems(ready, others);
    const refs = { name: nameRef, options: optionsRef, description: descriptionRef };
    const first = (["name", "options", "description"] as ColumnField[]).find((f) => found[f]);
    if (first) refs[first].current?.focus();
    else onSave(ready);
  }

  const describedBy = (field: ColumnField, hint?: string) =>
    [hint, problems[field] && `${id}-${field}-error`].filter(Boolean).join(" ") || undefined;

  return (
    <DialogContent
      className="max-w-lg"
      // A stray click outside would throw away what was typed.
      onInteractOutside={(event) => event.preventDefault()}
      onCloseAutoFocus={onCloseAutoFocus}
    >
      <DialogHeader>
        <DialogTitle>{label}</DialogTitle>
        <DialogDescription>
          CoCall fills it from the call and Materials, or works out a formula when it&apos;s
          calculated.
        </DialogDescription>
      </DialogHeader>
      <form onSubmit={handleSubmit} aria-label={label} noValidate className="space-y-5">
        <div className="space-y-1.5">
          <Label htmlFor={`${id}-name`} className="text-xs text-muted-foreground">
            Column name
          </Label>
          <Input
            ref={nameRef}
            id={`${id}-name`}
            value={column.name}
            maxLength={COLUMN_LIMITS.name}
            autoFocus
            autoComplete="off"
            placeholder="e.g. Price per seat"
            aria-invalid={problems.name ? true : undefined}
            aria-describedby={describedBy("name")}
            onChange={(event) => change({ name: event.target.value })}
            className="h-9 bg-card"
          />
          <FieldError id={`${id}-name-error`} problem={problems.name} />
        </div>
        <fieldset>
          <legend className="mb-1.5 text-xs font-medium text-muted-foreground">Data type</legend>
          <div className="grid grid-cols-4 gap-1.5">
            {COLUMN_TYPES.map((type) => {
              const Icon = TYPE_ICONS[type.value];
              const checked = column.type === type.value;
              return (
                <label
                  key={type.value}
                  className={cn(
                    "flex cursor-pointer flex-col gap-0.5 rounded-lg border bg-card px-2.5 py-2 transition-[border-color,box-shadow,background-color] has-focus-visible:ring-3 has-focus-visible:ring-ring/30",
                    checked
                      ? "border-ring bg-brand-soft/40 ring-1 ring-ring/50"
                      : "hover:border-foreground/25 hover:bg-muted/40",
                  )}
                >
                  <input
                    type="radio"
                    name={`${id}-type`}
                    value={type.value}
                    checked={checked}
                    onChange={() => change({ type: type.value })}
                    className="sr-only"
                  />
                  <span className="flex items-center gap-1.5">
                    <Icon
                      aria-hidden="true"
                      className={cn(
                        "size-3.5 shrink-0",
                        checked ? "text-brand-ink" : "text-muted-foreground",
                      )}
                    />
                    <span className="truncate text-xs font-medium">{type.label}</span>
                  </span>
                  <span
                    aria-hidden="true"
                    className="truncate text-[0.6875rem] text-muted-foreground"
                  >
                    {type.example}
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>
        {column.type === "enum" && (
          <OptionsInput
            ref={optionsRef}
            id={`${id}-options`}
            options={column.options}
            onChange={(update) =>
              setColumn((current) => ({ ...current, options: update(current.options) }))
            }
            pending={option}
            onPendingChange={setOption}
            problem={problems.options}
          />
        )}
        <div className="space-y-1.5">
          <CountedLabel
            htmlFor={`${id}-description`}
            count={`${column.description.length}/${COLUMN_LIMITS.description}`}
          >
            Description
          </CountedLabel>
          <TextArea
            ref={descriptionRef}
            id={`${id}-description`}
            rows={3}
            maxLength={COLUMN_LIMITS.description}
            value={column.description}
            aria-invalid={problems.description ? true : undefined}
            aria-describedby={describedBy("description", `${id}-description-hint`)}
            onChange={(event) => change({ description: event.target.value })}
            placeholder="e.g. The monthly price per seat agreed on the call"
            className="aria-invalid:border-destructive"
          />
          <FieldError id={`${id}-description-error`} problem={problems.description} />
          <p id={`${id}-description-hint`} className="text-xs text-muted-foreground">
            Say what it holds. If it&apos;s calculated, say how, e.g. “Seats × price per seat”.
          </p>
        </div>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onCancel}>
            Cancel
          </Button>
          <Button type="submit">{adding ? "Add column" : "Save changes"}</Button>
        </div>
      </form>
    </DialogContent>
  );
}
