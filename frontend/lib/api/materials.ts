import { z } from "zod";

import { meetingPath, NoContent, permanentlyQuery, request, upload } from "@/lib/api/http";

const SharingSchema = z.enum(["internal", "shareable"]);

const MaterialSchema = z.object({
  id: z.string(),
  filename: z.string(),
  sharing: SharingSchema,
  /** Indexing until the Knowledge Base has every part of it, and again after a sharing switch. */
  state: z.enum(["indexing", "ready", "failed"]),
  /** Why it failed, when it did. */
  failure: z.string().nullable(),
  /** Whether "Try again" (sending its sharing again) may mend a failed Material. */
  retryable: z.boolean(),
  uploaded_by: z.string(),
  uploaded_at: z.string(),
  /** When a Material in the Trash is purged for good; null for one not in the Trash. */
  purge_at: z.string().nullable(),
  /** Screened for instructions aimed at CoCall; meeting answers leave it out until then. */
  screened: z.boolean(),
  /** Where the screen found such instructions ("page 3"; "" for a file read whole): no answer
   * draws on those places. */
  left_out: z.array(z.string()),
});

export type Sharing = z.infer<typeof SharingSchema>;
export type Material = z.infer<typeof MaterialSchema>;

const materialsPath = (id: string) => `${meetingPath(id)}/materials`;
const materialPath = (id: string, materialId: string) =>
  `${materialsPath(id)}/${encodeURIComponent(materialId)}`;

export const listMaterials = (id: string) =>
  request(z.array(MaterialSchema), "GET", materialsPath(id));
/** Every upload is Internal, and Indexing until the Knowledge Base has it. */
export const uploadMaterial = (id: string, file: File) =>
  upload(MaterialSchema, materialsPath(id), file);
export const setMaterialSharing = (id: string, materialId: string, sharing: Sharing) =>
  request(MaterialSchema, "PATCH", materialPath(id, materialId), { sharing });
/** Moves the Material to the meeting's Trash, or purges it at once (from the Trash too). */
export const deleteMaterial = (id: string, materialId: string, permanently = false) =>
  request(NoContent, "DELETE", `${materialPath(id, materialId)}${permanentlyQuery(permanently)}`);
export const listMaterialTrash = (id: string) =>
  request(z.array(MaterialSchema), "GET", `${materialsPath(id)}/trash`);
/** Indexing again until the Knowledge Base has it back. */
export const restoreMaterial = (id: string, materialId: string) =>
  request(MaterialSchema, "POST", `${materialPath(id, materialId)}/restore`);

/** A PDF's "page N", the one place a browser can open a file at; a deck's slide it can't. */
const pdfPage = (location: string) => /^page (\d+)$/.exec(location)?.[1];

/**
 * Where the original file opens, at the PDF page cited when there is one; the backend redirects
 * to the file, and the fragment survives the redirect.
 */
export function materialFileUrl(id: string, materialId: string, location = ""): string {
  const page = pdfPage(location);
  return `${materialPath(id, materialId)}/file${page ? `#page=${page}` : ""}`;
}

/** What a link to `materialFileUrl` says: "Open page 3" where it opens there, else "Open the file". */
export function materialFileLabel(location = ""): string {
  return pdfPage(location) ? `Open ${location}` : "Open the file";
}
