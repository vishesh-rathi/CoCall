"use client";

import { useState } from "react";

import { type CleanExportFile, downloadCleanExport, type ExportFormat } from "@/lib/api";

type Props = { meetingId: string; onError: (failure: unknown) => void };

export function ExportControl({ meetingId, onError }: Props) {
  const [format, setFormat] = useState<ExportFormat>("markdown");
  const [translation, setTranslation] = useState(false);
  const [exporting, setExporting] = useState(false);

  async function exportTranscript() {
    setExporting(true);
    try {
      saveFile(await downloadCleanExport(meetingId, format, translation));
    } catch (failure) {
      onError(failure);
    } finally {
      setExporting(false);
    }
  }

  return (
    <div className="export-control">
      <label>
        Format{" "}
        <select
          value={format}
          onChange={(event) => setFormat(event.target.value as ExportFormat)}
        >
          <option value="markdown">Markdown</option>
          <option value="docx">Word (DOCX)</option>
        </select>
      </label>
      <label>
        <input
          type="checkbox"
          checked={translation}
          onChange={(event) => setTranslation(event.target.checked)}
        />{" "}
        Include English translation
      </label>
      <button type="button" onClick={exportTranscript} disabled={exporting}>
        {exporting ? "Exporting…" : "Export"}
      </button>
    </div>
  );
}

function saveFile({ blob, filename }: CleanExportFile) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  // Revoking in the same task can cancel the download in some browsers.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}
