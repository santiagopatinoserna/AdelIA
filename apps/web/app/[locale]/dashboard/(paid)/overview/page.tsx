import type { Metadata } from "next";
import { auth } from "@/lib/auth";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { Link } from "@/lib/navigation";
import { getTranslations } from "next-intl/server";
import { enrichment, history } from "@/lib/api-client";
import type { Profile } from "@/lib/enrichment-types";
import { DocumentCard } from "@/components/document-card";
import { HistoryChildren } from "@/components/history-children";
import { InstallPrompt } from "@/components/install-prompt";
import { CheckInPrompt } from "@/components/check-in-prompt";
import { CHECKIN_COOKIE, checkinIndexFromCookie } from "@/lib/checkin";
import { formatDay, formatMonth } from "@/lib/dates";
import { MessagesSquare, ClipboardList, PencilLine, Baby } from "lucide-react";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "dashboard" });
  return { title: t("title") };
}

// The API's own pattern (routers/history MONTH_PATTERN): a year it refuses is
// not sent, so a month typed by hand reads as the newest one, not as an error.
const MONTH = /^(19|20)\d{2}-(0[1-9]|1[0-2])$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function DashboardOverview({
  params,
  searchParams,
}: {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ month?: string | string[]; profile?: string | string[] }>;
}) {
  const { locale } = await params;
  const { month, profile } = await searchParams;
  const session = await auth();
  if (!session) redirect(`/${locale}/signin`);

  const t = await getTranslations("dashboard");
  // Historial is her child's record, a month at a time (GET /history): what she
  // noted, her documents and her recordings, by day, back to the month the
  // child was born (docs/specs/ADELIA_SIMPLE.md). Until 2026-11-25 it listed
  // the account's documents only, and a note confirmed in the panel could be
  // read back through a question and nowhere else. A month typed by hand that
  // is not one reads as the newest month, not as an error page.
  const wanted = typeof month === "string" && MONTH.test(month) ? month : undefined;
  // Whose record: the child in the address (the pills below put her there), or
  // the account's default. The API checks the id is hers and reads nothing for
  // one that is not.
  const child = typeof profile === "string" && UUID.test(profile) ? profile : undefined;
  // No catch around the record. A failed read used to become "no record", and
  // the page then told a mother with months of notes "Bienvenida a AdelIA,
  // sube tu primer informe" whenever the API restarted. An error is the error
  // page (app/[locale]/error.tsx), which says so and offers to try again.
  const [record, profiles] = await Promise.all([
    history(locale, wanted, child),
    enrichment.listProfiles().catch((): Profile[] => []),
  ]);
  // An id in the address that is not a child of hers reads as no id at all.
  if (child && !record.profile_id) redirect(`/${locale}/dashboard/overview`);
  const siblings = profiles.length > 1;
  // In the order she added them. The list comes default first, and the default
  // is the one she tapped last: the pills would swap places under her thumb.
  const byAge = [...profiles].sort((a, b) => a.created_at.localeCompare(b.created_at));

  // No row of tools under the title any more (docs/specs/ADELIA_SIMPLE.md,
  // "Quitar antes de añadir"). It had five pills (chat, questionnaire,
  // summaries, insights, import), one scrolling row between the title and her
  // record, and Historial is for reading the record. What still does something
  // for her is under the "Más" of the Guardar screen
  // (components/agent/panel-more.tsx).

  const steps = [
    { icon: PencilLine, title: t("step1Title"), body: t("step1Body") },
    { icon: MessagesSquare, title: t("step2Title"), body: t("step2Body") },
    { icon: ClipboardList, title: t("step3Title"), body: t("step3Body") },
  ];

  // First run (nothing noted, nothing filed): a calm, guided welcome, one
  // clear path, no jargon nav. A mom who has never done this should know
  // exactly what to do. That path is the field of Guardar, where she writes,
  // dictates or attaches (2026-12-15): it led to the upload page, with the
  // reflux questionnaire for whoever had no report, and what a mother has on
  // her first day is a feed or a weight, not a PDF.
  // With more than one child an empty record is that child's, not a first
  // run: the page below says whose it is and keeps the way to the other one.
  if (record.months.length === 0 && !siblings) {
    return (
      <main className="mx-auto max-w-2xl px-6 py-12">
        <InstallPrompt />
        <div className="ad-rise text-center">
          <span className="mx-auto inline-flex h-16 w-16 items-center justify-center rounded-2xl bg-primary-tint text-primary-text ring-1 ring-primary-tint-line">
            <Baby className="h-8 w-8" strokeWidth={1.8} />
          </span>
          <h1 className="mt-5 text-balance font-display text-3xl text-ink">
            {t("welcomeTitle")}
          </h1>
          <p className="mx-auto mt-3 max-w-md text-ink-soft">{t("welcomeSubtitle")}</p>
        </div>

        {/* grid-cols-1 = minmax(0,1fr): a bare `grid` makes an `auto` track
            that grows past the viewport when an item's min-content does. */}
        <ol className="mt-10 grid grid-cols-1 gap-3 sm:grid-cols-3">
          {steps.map((s, i) => (
            <li
              key={s.title}
              className="ad-card ad-rise flex min-w-0 flex-col p-5"
              style={{ animationDelay: `${120 + i * 90}ms` }}
            >
              <div className="flex items-center gap-2">
                <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary font-mono text-xs font-semibold text-on-primary">
                  {i + 1}
                </span>
                <s.icon className="h-4.5 w-4.5 text-primary-text" strokeWidth={2} />
              </div>
              <h2 className="mt-3 text-base text-ink">{s.title}</h2>
              <p className="mt-1 text-sm leading-relaxed text-ink-soft">{s.body}</p>
            </li>
          ))}
        </ol>

        <div className="mt-9 flex justify-center">
          <Link href="/dashboard" className="ad-btn ad-btn-primary px-6 py-3 text-base">
            <PencilLine className="h-4.5 w-4.5" strokeWidth={2.2} />
            {t("firstSaveCta")}
          </Link>
        </div>
      </main>
    );
  }

  // Check-in card: decided here from the cookie (lib/checkin) so it is in
  // the server HTML; a client-side decision inserted it after hydration and
  // shifted the whole page (CLS 0.138 on a phone).
  const checkinIndex = checkinIndexFromCookie(
    (await cookies()).get(CHECKIN_COOKIE)?.value,
    record.has_documents,
  );

  // Her record. The title names the child: the
  // page reads the default child, the one she picked last on the home, and a
  // mother of two must see whose lines these are.
  const shown = record.month;
  return (
    <main className="mx-auto max-w-4xl px-5 py-7 sm:px-6 sm:py-10">
        <InstallPrompt />
        {/* The check-in opened the page in an amber box with a filled button,
            four lines at 390 px, louder than the title (December redesign,
            problem 5). It is one quiet line above it now; it stays above, so
            nothing sits between her child's name and the record
            (e2e/redesign-screens). */}
        {checkinIndex !== null && <CheckInPrompt initialIndex={checkinIndex} />}
        <h1 className="min-w-0 text-balance font-display text-page text-ink">
          {record.name ? t("historyTitle", { name: record.name }) : t("title")}
        </h1>

        {siblings && (
          <HistoryChildren
            profiles={byAge.map((p) => ({ id: p.id, display_name: p.display_name }))}
            current={record.profile_id}
            locale={locale}
            label={t("childrenLabel")}
          />
        )}

        {/* The months that hold something, newest first: the month she was
            born is one tap away, not a page per empty month. One month needs
            no row. On a phone the row scrolls sideways under the gutter, so
            the cut pill at the edge says there is more; from sm up it wraps.

            Plain links, not next-intl's Link: a soft navigation that only
            changes the search params fetched its page and then never
            committed in the production build, the URL and the list unchanged
            (6 taps of 8 in the e2e runs of 2026-11-25; Next 15.5 with React
            19.2, vercel/next.js#83386, fixed upstream in React). A month is a
            page load and nothing on this page holds state to lose. */}
        {record.months.length > 1 && (
          <nav
            aria-label={t("monthsLabel")}
            className="-mx-5 mt-4 flex gap-2 overflow-x-auto px-5 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 [&::-webkit-scrollbar]:hidden"
          >
            {record.months.map((m) => (
              <a
                key={m}
                href={`/${locale}/dashboard/overview?month=${m}${child ? `&profile=${child}` : ""}`}
                aria-current={m === shown ? "page" : undefined}
                className={`ad-pill shrink-0 ${m === shown ? "!border-primary-text font-semibold" : ""}`}
              >
                {formatMonth(m, locale)}
              </a>
            ))}
          </nav>
        )}

        {record.days.length === 0 ? (
          <p className="mt-6 text-ink-soft">{t("monthEmpty")}</p>
        ) : (
          <div className="mt-7 flex flex-col gap-8">
            {record.days.map((d) => (
              // From lg the day sits in the margin, beside its lines, the way a
              // diary reads (December redesign, problem 7): the record is a
              // column of dates on the left and what happened on the right,
              // not a date over every block. A phone keeps it above.
              <section
                key={d.day}
                aria-labelledby={`day-${d.day}`}
                className="min-w-0 lg:grid lg:grid-cols-[11rem_minmax(0,1fr)] lg:gap-x-8"
              >
                {/* Hanken, not the serif: a day is a part of the page, and the
                    one Fraunces of the screen is its title (problem 6). */}
                <h2
                  id={`day-${d.day}`}
                  className="font-sans text-[0.9375rem] font-semibold text-ink-soft first-letter:uppercase lg:pt-3 lg:text-right"
                >
                  {formatDay(d.day, locale)}
                </h2>
                <div className="min-w-0">
                {/* What she noted, in the words the "¿Lo anoto así?" card used,
                    with her hour; a day she named without one shows none. */}
                {d.notes.length > 0 && (
                  <ul className="ad-card mt-2 flex flex-col divide-y divide-line px-4 lg:mt-0">
                    {d.notes.map((n) => (
                      <li
                        key={n.id}
                        data-kind={n.kind}
                        className="flex min-w-0 gap-4 py-3 text-base leading-snug text-ink"
                      >
                        {n.time ? (
                          <time className="w-11 shrink-0 tabular-nums text-ink-soft">{n.time}</time>
                        ) : (
                          // A line with no hour (a tick of her list) keeps the
                          // text column of the timed lines of its day.
                          d.notes.some((o) => o.time) && (
                            <span aria-hidden className="w-11 shrink-0" />
                          )
                        )}
                        <span className="min-w-0 break-words">{n.text}</span>
                      </li>
                    ))}
                  </ul>
                )}
                {/* Same minmax(0,1fr) rule: this list was 404px wide on a 390px
                    phone (a long file name's min-content) and pushed the tab bar. */}
                {d.documents.length > 0 && (
                  <ul className={`grid grid-cols-1 gap-3 sm:grid-cols-2 ${d.notes.length > 0 ? "mt-3" : "mt-2 lg:mt-0"}`}>
                    {d.documents.map((doc) => (
                      <li key={doc.id} className="min-w-0">
                        <DocumentCard doc={doc} locale={locale} />
                      </li>
                    ))}
                  </ul>
                )}
                </div>
              </section>
            ))}
          </div>
        )}
    </main>
  );
}
