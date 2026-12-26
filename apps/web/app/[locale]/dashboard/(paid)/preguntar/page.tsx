import type { Metadata } from "next";
import { getLocale, getTranslations } from "next-intl/server";

import { AgentCanvas } from "@/components/agent/agent-canvas";
import { agentThread } from "@/lib/api-client";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "dashboard" });
  return { title: t("navAsk") };
}

// "Preguntar", the third entry of the menu (docs/specs/ADELIA_SIMPLE.md,
// "Quitar antes de añadir"). It is the panel's own canvas in its ask mode, not
// the old chat page: only the panel's agent reads what she noted and answers
// with the trend (the chat surface lends the graph no `track`), and the answer
// "first from what is hers" is the point of this entry.
//
// A route of its own and not /dashboard?tab=ask: a soft navigation that only
// changes the search params does not always commit in this build (Next 15.5
// with React 19.2, vercel/next.js#83386; Historial's month links met it on
// 2026-11-25), and a tab that sometimes does nothing is worse than no tab. A
// path also leaves ?ask to the landing's question, which /dashboard owns.
//
// No "Hoy" and no guest flag: the ask screen shows neither the day's card nor
// "Más". The stored conversation is read for "Seguir la conversación" and
// fails open to nothing, as on /dashboard.
export default async function AskPage() {
  const locale = await getLocale();
  const thread = await agentThread().catch(() => null);
  return <AgentCanvas locale={locale} mode="ask" initialThread={thread} />;
}
