import type { Metadata } from "next";
import { Lightbulb, PencilLine } from "lucide-react";
import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

import { DailyChecklist } from "@/components/daily-checklist";
import { HistoryChildren } from "@/components/history-children";
import { daily, enrichment } from "@/lib/api-client";
import { auth } from "@/lib/auth";
import type { Profile } from "@/lib/enrichment-types";
import { Link } from "@/lib/navigation";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "daily" });
  return { title: t("title") };
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// Día a día (docs/specs/DIA_A_DIA.md; Santiago, 2026-12-21): the part of
// AdelIA that is about bringing her up and not about her health. One screen a
// day for one child: how old she is today, one idea to try, what most
// children do by the age she has reached, to tick, and what comes next.
//
// The API picks every line in code from CDC's lists (GET /daily); nothing on
// this page is written by a model, and nothing on it says whether her child is
// doing well. The child is the one in the address or the account's default,
// as in Historial, and the pills are Historial's.
export default async function DailyPage({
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
  // that looks as if there were nothing for her child today.
  const [day, profiles] = await Promise.all([
    daily(locale, child),
    enrichment.listProfiles().catch((): Profile[] => []),
  ]);
  // An id in the address that is not a child of hers reads as no id at all;
  // an account with no child yet has nothing to show here and one field where
  // to start.
  if (!day) redirect(child ? `/${locale}/dashboard/dia-a-dia` : `/${locale}/dashboard`);

  const t = await getTranslations("daily");
  const byAge = [...profiles].sort((a, b) => a.created_at.localeCompare(b.created_at));
  return (
    <main className="mx-auto max-w-2xl px-5 py-8 sm:px-6 sm:py-10">
      <h1 className="min-w-0 text-title text-ink">
        {day.name ? t("titleWithName", { name: day.name }) : t("title")}
      </h1>
      {day.age && (
        <p data-testid="daily-age" className="mt-1 text-base text-ink-soft">
          {day.age.text}
        </p>
      )}
      {day.age?.corrected && <p className="mt-1 text-sm text-ink-soft">{day.age.corrected}</p>}

      {profiles.length > 1 && (
        <HistoryChildren
          profiles={byAge.map((p) => ({ id: p.id, display_name: p.display_name }))}
          current={day.profile_id}
          locale={locale}
          label={t("childrenLabel")}
          path="dia-a-dia"
        />
      )}

      {day.reason === "no_birth_date" && (
        <p className="mt-6 text-base text-ink">
          {t("noBirthDate")}{" "}
          <Link href="/dashboard/enrichment/profiles" className="font-medium text-primary-text underline">
            {t("addBirthDate")}
          </Link>
        </p>
      )}
      {day.reason === "beyond" && <p className="mt-6 text-base text-ink">{t("beyond")}</p>}

      {day.idea && (
        <section
          aria-labelledby="daily-idea-title"
          data-testid="daily-idea"
          data-idea={day.idea.id}
          className="ad-card mt-6 p-4"
        >
          <h2 id="daily-idea-title" className="flex items-center gap-2 font-sans text-base font-semibold text-ink">
            <Lightbulb className="h-5 w-5 shrink-0 text-primary-text" strokeWidth={1.9} aria-hidden />
            {t("ideaTitle")}
          </h2>
          <p className="mt-2 text-base leading-relaxed text-ink">{day.idea.text}</p>
        </section>
      )}

      {(day.reached || day.coming) && (
        <>
          <p className="mt-6 text-sm text-ink-soft">{t("tickHint")}</p>
          <DailyChecklist
            profileId={day.profile_id}
            locale={locale}
            reached={day.reached}
            coming={day.coming}
          />
          <p className="mt-8 text-base text-ink">
            {t("tellMore")}{" "}
            <Link href="/dashboard" className="inline-flex items-center gap-1 font-medium text-primary-text underline">
              <PencilLine className="h-4 w-4" strokeWidth={2} aria-hidden />
              {t("tellMoreCta")}
            </Link>
          </p>
        </>
      )}

      {day.disclaimer && day.source && (
        <div data-testid="daily-source" className="mt-8 border-t border-line pt-4 text-sm leading-relaxed text-ink-soft">
          <p>{day.disclaimer}</p>
          <p className="mt-2">
            {t("source")}{" "}
            <a href={day.source.url} target="_blank" rel="noopener noreferrer" className="underline">
              {day.source.name}
            </a>
          </p>
        </div>
      )}
    </main>
  );
}
