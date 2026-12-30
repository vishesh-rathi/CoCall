type FileRule = {
  /** The extensions the backend reads, as a file input's `accept`. */
  accept: string;
  /** What to say of a file of any other type. */
  unreadable: (filename: string) => string;
  /** The largest it may be, and what it would be: "an Outline". */
  limit?: { megabytes: number; as: string };
};

/**
 * Why a picked file can't be sent, said before sending it, or null if it may go. The backend
 * checks the contents too; this only spares sending a file it would refuse outright.
 */
export function pickedFileProblem(file: File, { accept, unreadable, limit }: FileRule) {
  const dot = file.name.lastIndexOf(".");
  const extension = dot > 0 ? file.name.slice(dot).toLowerCase() : "";
  if (!accept.split(",").includes(extension)) return unreadable(file.name);
  if (file.size === 0) return `“${file.name}” is empty. Check it's the file you meant to upload.`;
  if (limit && file.size > limit.megabytes * 1024 * 1024) {
    return `“${file.name}” is too large for ${limit.as}. Files up to ${limit.megabytes} MB can be uploaded.`;
  }
  return null;
}
