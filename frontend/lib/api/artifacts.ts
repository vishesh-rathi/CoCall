import { z } from "zod";

import { meetingPath, NoContent, permanentlyQuery, request, upload } from "@/lib/api/http";

const KindSchema = z.enum(["document", "spreadsheet", "deck"]);
const LengthSchema = z.enum(["short", "standard", "detailed"]);
const SourceSchema = z.enum(["transcript", "shareable", "internal"]);
const ColumnTypeSchema = z.enum([
  "text",
  "number",
  "currency",
  "percentage",
  "date",
  "boolean",
  "enum",
]);

/** One column the requester wants in a Spreadsheet: CoCall decides whether a formula fills it. */
const ColumnSchema = z.object({
  name: z.string(),
  type: ColumnTypeSchema,
  /** What it holds and how to fill it. */
  description: z.string(),
  /** An Enum's only values; empty for any other type. */
  options: z.array(z.string()),
});

/** A Deck's Outline as the backend read it: sent back as is with the Deck's request. */
const OutlineSchema = z.object({
  filename: z.string(),
  text: z.string(),
});

const VersionSchema = z.object({
  number: z.number().int(),
  status: z.enum(["queued", "writing", "ready", "failed"]),
  title: z.string().nullable(),
  /** Why it failed, as a sentence to show. */
  failure: z.string().nullable(),
  /** Figures in the file found in none of its sources, each flagged in the file. */
  unsupported_figures: z.number().int(),
  created_at: z.string(),
  finished_at: z.string().nullable(),
  /** What a Revision asked to change; null for Version 1. */
  change: z.string().nullable(),
  /** It cites a Material deleted since: unchanged, but its sources can't be checked here. */
  drew_on_removed_material: z.boolean(),
});

export const ArtifactSchema = z.object({
  id: z.string(),
  kind: KindSchema,
  request: z.string(),
  length: LengthSchema,
  sources: z.array(SourceSchema),
  /** A Spreadsheet's columns, in order; empty for any other kind. */
  columns: z.array(ColumnSchema),
  /** The name of a Deck's Outline file; null without one. */
  outline: z.string().nullable(),
  /** A Deck's Theme; null for any other kind. */
  theme: z.object({ key: z.string(), name: z.string() }).nullable(),
  requested_by: z.string(),
  created_at: z.string(),
  /** Newest first. */
  versions: z.array(VersionSchema).min(1),
  /** A Version is Ready, none is being written, and there's room for another. */
  revisable: z.boolean(),
  /** When one in the Trash is purged for good; null for one not in the Trash. */
  purge_at: z.string().nullable(),
});

export type ArtifactKind = z.infer<typeof KindSchema>;
export type ArtifactLength = z.infer<typeof LengthSchema>;
export type ArtifactSource = z.infer<typeof SourceSchema>;
export type ColumnType = z.infer<typeof ColumnTypeSchema>;
export type ArtifactColumn = z.infer<typeof ColumnSchema>;
export type ArtifactVersion = z.infer<typeof VersionSchema>;
export type DeckOutline = z.infer<typeof OutlineSchema>;
export type Artifact = z.infer<typeof ArtifactSchema>;

export type ArtifactRequest = { request: string; sources: ArtifactSource[] } & (
  | { kind: "document"; length: ArtifactLength }
  /** `theme`: a Preset's key or an uploaded Theme's id (ADR 0022). */
  | { kind: "deck"; theme: string; length: ArtifactLength }
  /** The Outline sets the slides, so no length is asked. */
  | { kind: "deck"; theme: string; outline: DeckOutline }
  /** In order: at least one. No length: the sources decide how many rows it holds. */
  | { kind: "spreadsheet"; columns: ArtifactColumn[] }
);

const artifactsPath = (id: string) => `${meetingPath(id)}/artifacts`;
const artifactPath = (id: string, artifactId: string) =>
  `${artifactsPath(id)}/${encodeURIComponent(artifactId)}`;

export const listArtifacts = (id: string) =>
  request(z.array(ArtifactSchema), "GET", artifactsPath(id));
/** Queued at once; written in the background, its progress pushed over the live websocket. */
export const createArtifact = (id: string, body: ArtifactRequest) =>
  request(ArtifactSchema, "POST", artifactsPath(id), body);
/** A Deck's Outline read from `file`, kept nowhere until it is sent with the request. */
export const readOutline = (id: string, file: File) =>
  upload(OutlineSchema, `${artifactsPath(id)}/outlines`, file);
/** The next Version, rewritten from the latest Ready one to make `change`. */
export const reviseArtifact = (id: string, artifactId: string, change: string) =>
  request(ArtifactSchema, "POST", `${artifactPath(id, artifactId)}/revisions`, { change });
/** Moves every Version to the meeting's Trash, or purges them at once (from the Trash too). */
export const deleteArtifact = (id: string, artifactId: string, permanently = false) =>
  request(NoContent, "DELETE", `${artifactPath(id, artifactId)}${permanentlyQuery(permanently)}`);
export const listArtifactTrash = (id: string) =>
  request(z.array(ArtifactSchema), "GET", `${artifactsPath(id)}/trash`);
export const restoreArtifact = (id: string, artifactId: string) =>
  request(ArtifactSchema, "POST", `${artifactPath(id, artifactId)}/restore`);

/** Where a Ready Version downloads: the backend redirects to a short-lived link. */
export const artifactFileUrl = (id: string, artifactId: string, number: number) =>
  `${artifactPath(id, artifactId)}/versions/${number}/file`;
