import { pickedFileProblem } from "@/lib/files";

/** The file types the backend can read Meeting Materials from. */
export const MATERIAL_FILE_TYPES = ".pdf,.docx,.pptx,.xlsx,.csv,.txt,.md";

/** Why a picked file can't be uploaded, or null if it may go. */
export const fileProblem = (file: File) =>
  pickedFileProblem(file, {
    accept: MATERIAL_FILE_TYPES,
    unreadable: (name) =>
      `CoCall can't read “${name}”. Upload a PDF, Word, PowerPoint, Excel, CSV, text or Markdown file.`,
  });
