import {
  ApiError,
  meetingPath,
  sendFresh,
  SOMETHING_WENT_WRONG,
  throwIfFailed,
} from "@/lib/api/http";
import type { Script } from "@/lib/api/transcript";

export type ExportFormat = "pdf" | "docx" | "markdown";
/** `scripts` are the transcripts included, each in a section of its own. */
export type ExportRequest = {
  format: ExportFormat;
  scripts: Script[];
  translation: boolean;
};
export type ExportedFile = { blob: Blob; filename: string };

/** The meeting's Transcription as a document, with times in IST. */
export async function downloadExport(id: string, request: ExportRequest): Promise<ExportedFile> {
  const query = new URLSearchParams([
    ["format", request.format],
    ...request.scripts.map((script) => ["script", script]),
    ["translation", String(request.translation)],
  ]);
  const response = await sendFresh(`${meetingPath(id)}/export?${query}`, {
    credentials: "same-origin",
  });
  await throwIfFailed(response);
  const filename = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "");
  if (!filename?.[1]) {
    console.error("The export came without a file name");
    throw new ApiError(response.status, SOMETHING_WENT_WRONG);
  }
  return { blob: await response.blob(), filename: filename[1] };
}
