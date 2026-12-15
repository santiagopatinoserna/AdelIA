// Check-in card of /dashboard/overview (the "panel that asks you things").
// Whether it shows, and which prompt, is decided on the SERVER from a cookie
// so the card is part of the first paint: deciding it in a client effect
// (localStorage) inserted it after hydration and pushed the whole page down
// (CLS 0.138 on a 390px phone, over the 0.1 threshold, for every returning
// user). Shared by the page (reads) and components/check-in-prompt (writes).
export const CHECKIN_COOKIE = "adelia_checkin";
export const CHECKIN_INTERVAL_MS = 3 * 24 * 60 * 60 * 1000; // ask again at most every 3 days

// Three high-intent rotations only: each pairs one clear action with its
// destination. More than three reads as a nag and dilutes the ask.
//
// The two that say «Preguntar» open "Preguntar" (2026-12-15, docs/specs/
// ADELIA_SIMPLE.md). "weight" («cómo va la curva de crecimiento») opened the
// reflux questionnaire, which has no curve, and "doubt" the old chat, which
// does not read what she noted: «¿Cómo va su peso?» is one tap on the ask
// screen and is answered from her notes. "upload" keeps the upload page: its
// button says «Subir» and that page is nothing but the file picker.
export const CHECKIN_PROMPTS = [
  { key: "upload", href: "/dashboard/upload" },
  { key: "weight", href: "/dashboard/preguntar" },
  { key: "doubt", href: "/dashboard/preguntar" },
] as const;

// Cookie value: "<last ack, epoch ms>.<next prompt index>". Absent or
// garbled = never acknowledged, so the first prompt shows.
//
// "upload" asks for the first report, so it passes its turn once there is one
// (2026-12-15): it was the first thing on Historial for a mother who had just
// uploaded hers, and for the guest, whose Lucía comes with reports.
export function checkinIndexFromCookie(
  raw: string | undefined,
  hasDocuments: boolean,
  now = Date.now(),
): number | null {
  const [last = 0, next = 0] = (raw ?? "").split(".").map((s) => Number.parseInt(s, 10) || 0);
  if (now - last <= CHECKIN_INTERVAL_MS) return null;
  const index = next % CHECKIN_PROMPTS.length;
  return hasDocuments && CHECKIN_PROMPTS[index].key === "upload"
    ? (index + 1) % CHECKIN_PROMPTS.length
    : index;
}

export function checkinCookie(nextIndex: number, now = Date.now()): string {
  return `${CHECKIN_COOKIE}=${now}.${nextIndex}; path=/; max-age=31536000; samesite=lax`;
}
