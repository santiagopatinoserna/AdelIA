// The one way a file of hers reaches the vault from the browser: the upload
// screen (components/upload-zone.tsx) and the clip of the panel's field
// (components/agent/agent-input.tsx) send it through here, so both file it
// under the child she has open and both refuse the same things.

export const UPLOAD_MAX_BYTES = 25 * 1024 * 1024; // 25 MB: photos, PDFs, voice notes
export const UPLOAD_ACCEPT = "application/pdf,image/png,image/jpeg,audio/*";

// Keys of the `upload` namespace, so every caller says the same sentence.
export type UploadError = "errType" | "errSize" | "errGeneric";

// A mother can drop anything, and `accept` only filters the browse dialog:
// type and size are checked before a byte leaves the phone.
export function rejectReason(file: File): "errType" | "errSize" | null {
  const okType =
    file.type === "application/pdf" ||
    file.type === "image/png" ||
    file.type === "image/jpeg" ||
    file.type.startsWith("audio/");
  if (!okType) return "errType";
  if (file.size > UPLOAD_MAX_BYTES) return "errSize";
  return null;
}

export type UploadResult = { ok: true; id: string | null } | { ok: false; error: UploadError };

// `profileId` is the child the document belongs to. Without it every upload
// landed with profile_id NULL, so a mother of two filed both children's
// reports into one undivided pile and the chat answered one child's question
// out of the other's lab results (audit 4.1, 4.2).
export async function uploadDocument(file: File, profileId: string | null): Promise<UploadResult> {
  const reason = rejectReason(file);
  if (reason) return { ok: false, error: reason };
  try {
    const fd = new FormData();
    fd.append("file", file);
    if (profileId) fd.append("profile_id", profileId);
    // Same-origin proxy signs the request server-side: the JWT never reaches
    // the browser (invariant since the api split).
    const res = await fetch("/api/backend/documents", { method: "POST", body: fd });
    if (res.status === 413) return { ok: false, error: "errSize" };
    if (!res.ok) return { ok: false, error: "errGeneric" };
    const doc = (await res.json().catch(() => null)) as { id?: unknown } | null;
    return { ok: true, id: typeof doc?.id === "string" ? doc.id : null };
  } catch {
    // Never a raw "status 500" to a parent: one friendly, localized line.
    return { ok: false, error: "errGeneric" };
  }
}
