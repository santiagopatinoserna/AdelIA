"use client";

import { signIn } from "next-auth/react";

import { track } from "@/lib/analytics";

// "La demo es la app real" (2026-11-06). Her first question, a suggestion,
// "Grabar la consulta" or the landing's Día a día (December redesign) opens
// the real app with Lucía: a guest session is created without asking for
// anything (lib/auth.ts, provider "guest") and a question is answered there by
// the agent, once. Only when the guest cannot be created (the API's anti-bot
// brake, an outage) does the landing answer itself through the keyless
// /api/demo/ask, so the question is never lost.
// `hasSession`: she already has a space (or an account) in this browser.
export async function openGuestSpace(locale: string, hasSession: boolean): Promise<boolean> {
  if (hasSession) return true;
  try {
    const res = await signIn("guest", { redirect: false, locale });
    const ok = Boolean(res?.ok && !res.error);
    // A funnel step, sent before the navigation that follows (no-op without
    // consent). Never the question: only that a space was opened.
    if (ok) track("guest_created", { now: true });
    return ok;
  } catch {
    return false;
  }
}
