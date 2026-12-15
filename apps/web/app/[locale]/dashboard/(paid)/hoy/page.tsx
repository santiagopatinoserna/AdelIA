import type { Metadata } from "next";
import { PencilLine } from "lucide-react";
import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

import { TodayCard } from "@/components/today-card";
import { today } from "@/lib/api-client";
import { auth } from "@/lib/auth";
import { Link } from "@/lib/navigation";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "today" });
  return { title: t("title") };
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// The detail behind the one line of Guardar (components/today-card, TodayLine):
// each dose by its name, the last reading beside the one before, and the line
// of her plan. It is the card that stood on Guardar until 2026-12-15, on a page
// she opens when she wants it, reached from that line and from nowhere else.
//
// The child is in the address, put there by the line she tapped: with two
// children "the default one" can change under her from another phone.
export default async function TodayPage({
  params,
  searchParams,
}: {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ profile?: string | string[] }>;
}) {
  const { locale } = await params;
  const { profile } = await searchParams;
  const session = await auth();
  if (!session) redirect(`/${locale}/signin`);

  const child = typeof profile === "string" && UUID.test(profile) ? profile : undefined;
  // No catch, as in Historial: a failed read is the error page, never a page
  // that says nothing is due.
  const day = await today(locale, child);
  // Nothing due, or an id that is not a child of hers: the line that leads here
  // would not be on Guardar either, so there is no empty page to keep.
  if (day.items.length === 0) redirect(`/${locale}/dashboard`);

  const t = await getTranslations("today");
  return (
    <main className="mx-auto max-w-2xl px-5 py-8 sm:px-6 sm:py-10">
      <TodayCard name={day.name} items={day.items} />
      {/* The vaccine line ends in "si está puesta, dímelo y lo apunto", and the
          field where she says it is on the other screen. */}
      {day.items.some((item) => item.kind === "vaccine") && (
        <Link href="/dashboard" className="ad-btn ad-btn-primary">
          <PencilLine className="h-4.5 w-4.5" strokeWidth={2.2} aria-hidden />
          {t("noteIt")}
        </Link>
      )}
    </main>
  );
}
