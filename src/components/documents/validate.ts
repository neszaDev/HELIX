export const MAX_UPLOAD_BYTES = 4 * 1024 * 1024; // matches the API's MAX_UPLOAD_MB default

const TYPES: Record<string, string> = { pdf: "application/pdf", txt: "text/plain" };

/** Client-side first pass; the API checks the bytes again. Null means the file may be sent. */
export function validateFile(f: File): string | null {
  const ext = f.name.split(".").pop()?.toLowerCase() ?? "";
  const expected = TYPES[ext];
  // Some systems report no type for a dragged file: let the extension decide then.
  if (!expected || (f.type !== "" && f.type !== expected)) return "Only PDF or TXT files.";
  if (f.size > MAX_UPLOAD_BYTES) return "Larger than 4 MB.";
  return null;
}
