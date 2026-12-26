import { useTranslations } from "next-intl";
import { Bookmark, ChevronRight, Syringe, Thermometer } from "lucide-react";

import type { TodayItem } from "@/lib/api-endpoints";
import { Link } from "@/lib/navigation";

// What is due today (vision note 2026-10-22), computed by the API from her own
// tables (vaccination calendar, observations, the last stored plan); the web
// draws the lines it gets and adds nothing. Two sizes of the same thing:
//   * TodayLine, on Guardar: one line with what is pending and the way to the
//     detail (2026-12-15);
//   * TodayCard, on /dashboard/hoy: every line whole.
// The card was the one on Guardar, between the greeting and the field. A baby
// of seven months with no vaccine noted made it eight lines of vaccine names,
// on the screen where she had come to write down a feed.
//
// Nothing due, nothing drawn: an empty line would be the filler the home is
// designed not to have.

const ICONS = { vaccine: Syringe, observation: Thermometer, remember: Bookmark } as const;
// A due vaccine is a reminder, in the warning colour, not the error red of an
// emergency (AUDITORIA_UX.md, problems 6 and 7).
const tone = (item: TodayItem) => (item.tone === "warn" ? "text-warning-text" : "text-ink");

// The page fetches GET /today next to the rest of the server-side reads, so
// the line arrives in the first HTML and never pops in after the greeting. Not
// async and no server-only import: when she picks another child,
// components/today-follows-child draws it in the browser from the new child's
// /today, with the same markup.
//
// One line whatever it says: a plan's reminder longer than the phone is cut
// with an ellipsis, and whole one tap away. The whole row is the link's target
// (after:inset-0), not the three letters of "Ver". The name is for a screen
// reader; on the screen the h1 right above it is "¿Cómo está Nora?".
export function TodayLine({
  profileId,
  name,
  line,
}: {
  profileId: string | null;
  name: string | null;
  line: TodayItem | null;
}) {
  const t = useTranslations("today");
  if (!line) return null;
  const Icon = ICONS[line.kind] ?? Bookmark;
  return (
    <section
      aria-labelledby="today-line-title"
      data-testid="today-line"
      data-kind={line.kind}
      className="ad-card ad-rise relative mb-5 mt-2 flex min-h-12 items-center gap-2.5 px-4 text-base"
    >
      <h2 id="today-line-title" className="shrink-0 font-sans text-base font-semibold text-ink">
        {t("title")}
        {name && <span className="sr-only"> {t("withName", { name })}</span>}
      </h2>
      <Icon className={`h-5 w-5 shrink-0 ${tone(line)}`} strokeWidth={1.9} aria-hidden />
      <p className={`min-w-0 flex-1 truncate ${tone(line)}`}>{line.text}</p>
      <Link
        href={profileId ? `/dashboard/hoy?profile=${profileId}` : "/dashboard/hoy"}
        className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-end gap-0.5 text-sm font-medium text-primary-text after:absolute after:inset-0 after:rounded-[inherit]"
      >
        {t("see")}
        <span className="sr-only"> {t("seeWhat")}</span>
        <ChevronRight className="h-4 w-4" strokeWidth={2} aria-hidden />
      </Link>
    </section>
  );
}

// The doses by visit, as her vaccination card lists them. In a sentence, seven
// of them were eight lines in the warning colour with nothing to look for.
function Doses({ item, visits }: { item: TodayItem; visits: { at: string; names: string[] }[] }) {
  return (
    <div className="min-w-0">
      <p className="font-medium">{item.lead}</p>
      {visits.map((visit) => (
        <div key={visit.at} className="mt-3 text-ink">
          <p className="text-sm text-ink-soft first-letter:uppercase">{visit.at}</p>
          <ul>
            {visit.names.map((dose) => (
              <li key={dose} className="mt-1">
                {dose}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {item.close && <p className="mt-3 text-ink-soft">{item.close}</p>}
    </div>
  );
}

// The detail. The region is named after the heading so a screen reader lands
// on "Hoy con Nora", not on "region".
export function TodayCard({ name, items }: { name: string | null; items: TodayItem[] }) {
  const t = useTranslations("today");
  if (items.length === 0) return null;
  return (
    <section aria-labelledby="today-card-title" className="ad-card ad-rise mb-5 p-4" data-testid="today-card">
      <h1 id="today-card-title" className="font-sans text-lg font-semibold leading-snug text-ink">
        {name ? t("titleWithName", { name }) : t("title")}
      </h1>
      <ul className="mt-1 flex flex-col divide-y divide-line">
        {items.map((item) => {
          const Icon = ICONS[item.kind] ?? Bookmark;
          return (
            <li
              key={item.kind}
              data-kind={item.kind}
              className={`flex items-start gap-3 py-2.5 text-base leading-snug last:pb-0 ${tone(item)}`}
            >
              <Icon className="mt-0.5 h-5 w-5 shrink-0" strokeWidth={1.9} aria-hidden />
              {item.visits ? <Doses item={item} visits={item.visits} /> : item.text}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
