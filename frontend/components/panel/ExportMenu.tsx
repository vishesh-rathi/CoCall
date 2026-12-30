"use client";

import { DownloadIcon } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { BusyButton } from "@/components/common/BusyButton";
import { ErrorAlert } from "@/components/common/ErrorAlert";
import { SegmentedControl } from "@/components/common/SegmentedControl";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Separator } from "@/components/ui/separator";
import { useApiErrors } from "@/hooks/useApiErrors";
import {
  downloadExport,
  type ExportedFile,
  type ExportFormat,
  messageOf,
  type Script,
  SignedOutError,
} from "@/lib/api";

type Contents = Script | "both";

const CONTENTS: { value: Contents; label: string; description: string }[] = [
  { value: "native", label: "Native", description: "Each language in its own script" },
  { value: "code_mixed", label: "Code-mixed", description: "Every word in Latin letters" },
  { value: "both", label: "Both", description: "Native, then code-mixed, each in its own section" },
];

const SCRIPTS: Record<Contents, Script[]> = {
  native: ["native"],
  code_mixed: ["code_mixed"],
  both: ["native", "code_mixed"],
};

const FORMATS: { value: ExportFormat; label: string }[] = [
  { value: "pdf", label: "PDF" },
  { value: "docx", label: "Word" },
  { value: "markdown", label: "Markdown" },
];

type Props = { meetingId: string; script: Script };

/** Downloads the Meeting Transcription: the backend makes the stored Transcript readable on request. */
export function ExportMenu({ meetingId, script }: Props) {
  const [open, setOpen] = useState(false);
  const shown = useRef(false);
  // Opening the menu starts from the script on screen; the choice is the reader's after that.
  const [contents, setContents] = useState<Contents>(script);
  const [format, setFormat] = useState<ExportFormat>("pdf");
  const [translation, setTranslation] = useState(false);
  const [exporting, setExporting] = useState(false);
  const { error, setError, handleError } = useApiErrors();

  function handleOpenChange(next: boolean) {
    if (next) {
      setContents(script);
      setError(null);
    }
    setOpen(next);
    shown.current = next;
  }

  async function download() {
    setExporting(true);
    setError(null);
    try {
      const file = await downloadExport(meetingId, {
        format,
        scripts: SCRIPTS[contents],
        translation,
      });
      saveFile(file);
      setOpen(false);
      toast.success("Meeting Transcription downloaded", { description: file.filename });
    } catch (failure) {
      handleError(failure);
      // Closed while it was being prepared, the menu can't show why.
      if (!shown.current && !(failure instanceof SignedOutError)) {
        toast.error("Couldn't export", { description: messageOf(failure) });
      }
    } finally {
      setExporting(false);
    }
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <Button variant="outline" className="h-9 bg-card px-3 data-[state=open]:bg-muted">
          <DownloadIcon data-icon="inline-start" />
          Export
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="end"
        className="w-[min(23rem,calc(100vw-2rem))] gap-0 overflow-hidden rounded-2xl p-0 shadow-[var(--shadow-float)]"
        aria-label="Export the Meeting Transcription"
      >
        <div className="space-y-1 px-4 pt-4 pb-3">
          <h3 className="text-[0.9375rem] font-semibold tracking-tight">Export transcription</h3>
          <p className="text-[0.8125rem] text-muted-foreground">
            Fillers and false starts are removed; figures stay exactly as spoken. Times are in IST.
          </p>
        </div>
        <Separator />
        <div className="space-y-5 p-4">
          <fieldset className="space-y-2">
            <legend className="mb-2 text-[0.8125rem] font-medium text-muted-foreground">
              Transcript
            </legend>
            <RadioGroup
              value={contents}
              onValueChange={(value) => setContents(value as Contents)}
              className="gap-1.5"
            >
              {CONTENTS.map((option) => (
                <Label
                  key={option.value}
                  htmlFor={`export-${option.value}`}
                  className="flex cursor-pointer items-start gap-3 rounded-xl border px-3 py-2.5 font-normal transition-colors hover:bg-faint has-[[data-state=checked]]:border-brand/50 has-[[data-state=checked]]:bg-brand-soft/60"
                >
                  <RadioGroupItem
                    id={`export-${option.value}`}
                    value={option.value}
                    aria-labelledby={`export-${option.value}-label`}
                    aria-describedby={`export-${option.value}-description`}
                    className="mt-0.5"
                  />
                  <span className="space-y-0.5">
                    <span id={`export-${option.value}-label`} className="block text-sm font-medium">
                      {option.label}
                    </span>
                    <span
                      id={`export-${option.value}-description`}
                      className="block text-[0.8125rem] text-muted-foreground"
                    >
                      {option.description}
                    </span>
                  </span>
                </Label>
              ))}
            </RadioGroup>
          </fieldset>
          <div className="space-y-2">
            <span
              id="export-format"
              className="block text-[0.8125rem] font-medium text-muted-foreground"
            >
              Format
            </span>
            <SegmentedControl
              options={FORMATS}
              value={format}
              onChange={setFormat}
              aria-labelledby="export-format"
              className="w-full"
            />
          </div>
          <Label className="flex cursor-pointer items-center gap-2.5 font-normal">
            <Checkbox
              checked={translation}
              onCheckedChange={(checked) => setTranslation(checked === true)}
            />
            <span className="text-sm">Add an English translation below each line</span>
          </Label>
          {error && <ErrorAlert>{error}</ErrorAlert>}
        </div>
        <Separator />
        <div className="bg-faint p-3">
          <BusyButton
            className="h-10 w-full rounded-[0.625rem]"
            busy={exporting}
            busyLabel="Preparing…"
            icon={DownloadIcon}
            onClick={download}
          >
            Download
          </BusyButton>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function saveFile({ blob, filename }: ExportedFile) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  // Revoking in the same task can cancel the download in some browsers.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}
