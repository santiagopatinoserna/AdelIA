import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

import { DailyBoard } from "@/components/daily-board";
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
// AdelIA that is about bringing a child up and not about health. One screen a
// day for one child, read from top to bottom (components/daily-board): the
// age today, a game to play, what has to be done today, and one list where
// what the child already does and what is left to learn are told apart at a
// glance.
//
// The API picks every line in code from CDC's lists (GET /daily); nothing on
// this page is written by a model, and nothing on it says whether the child is
// doing well. The child is the one in the address or the account's default,
// as in Historial, and the pills are Historial's.
//
// Written for a mother or a father alike (Santiago, 2026-12-21): no word on
// it says who is reading. Its door is under "Más" on Guardar and in the
// palette; the menu stays Guardar, Historial and Preguntar.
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
  // Whose day it is and how old: one line of name, large, and the age under
  // it. No label over it: the page is the child's. The h1 is the first child
  // of <main> (e2e/dia-a-dia); the rest of the head goes into the board's left
  // column, so on a desktop the name stands over today and the list beside.
  const head = (
    <>
      {day.age && (
        <p data-testid="daily-age" className="mt-2 text-lg text-ink-soft">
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

      {/* What is new today, in dates: a month turned, a list reached, how far
          the next one is. Nothing when nothing is. Plain lines: a calendar
          icon in front of each said «date» twice (December redesign). */}
      {day.news.length > 0 && (
        <ul data-testid="daily-news" aria-label={t("newsLabel")} className="mt-3 flex flex-col gap-0.5">
          {day.news.map((line) => (
            <li key={line} className="text-[0.9375rem] leading-snug text-ink-soft">
              {line}
            </li>
          ))}
        </ul>
      )}
    </>
  );

  // From lg the page is two columns, today on the left and the list of the
  // age on the right (components/daily-board): on a desktop the list was a
  // screen below the game (December redesign, problem 7), and nothing on the
  // page is hidden either way. The grid is <main> itself; on a phone it is the
  // one column it was, in the same order.
  return (
    <main className="mx-auto max-w-2xl px-5 py-7 sm:px-6 sm:py-10 lg:grid lg:max-w-6xl lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)] lg:grid-rows-[auto_1fr] lg:gap-x-16 lg:px-10 xl:gap-x-20">
      <h1 className="min-w-0 text-balance font-display text-4xl leading-none text-ink lg:col-start-1 lg:row-start-1 lg:text-5xl">
        {day.name ?? t("title")}
      </h1>
      {day.reason !== "no_birth_date" ? (
        <DailyBoard day={day} locale={locale} head={head} />
      ) : (
        <div className="lg:col-start-1 lg:row-start-2">{head}</div>
      )}

      {day.disclaimer && day.source && (
        <div data-testid="daily-source" className="mt-10 border-t border-line pt-4 text-sm leading-relaxed text-ink-soft lg:col-span-2 lg:row-start-3">
          <p>{day.disclaimer}</p>
          <p className="mt-2">
            {t("source")}{" "}
            {/* Two lines in Spanish and French: inline, so it still breaks
                after «Fuente:», and 44 px a line (globals.css, ad-tap-wrap). */}
            <a
              href={day.source.url}
              target="_blank"
              rel="noopener noreferrer"
              data-testid="daily-source-link"
              className="ad-tap-wrap underline"
            >
              <span>{day.source.name}</span>
            </a>
          </p>
        </div>
      )}
    </main>
  );
}
