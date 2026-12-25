"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { ChevronDown } from "lucide-react";

import { tickMilestone } from "@/lib/api-client-browser";
import type { DailyMilestone, DailyStage } from "@/lib/api-endpoints";

// The two lists of Día a día (docs/specs/DIA_A_DIA.md): the one the child has
// reached and the one that comes next. Each line is a real checkbox whose
// label is the sentence; ticking it is how a parent tells AdelIA «ya lo hace»,
// and the API keeps it as a note (POST /daily/milestones).
//
// Each list is folded behind one row that says how many lines are left to look
// at. The page is opened with a baby in one arm: the first screen is today's
// idea, and thirteen lines are one tap away, not thirteen lines to scroll past
// every day. The list reached opens by itself while nothing in it is ticked,
// which is the first visit.
//
// The tick shows at once and is undone if the request fails, with a line that
// says so: a box that looks ticked and was never saved is a note the parent
// believes they have. Both lists live in one component because the sentence
// about the pediatrician under the first one depends on what is ticked now,
// not on what was ticked when the page was drawn.
//
// Nothing here judges. An unticked line is a line nobody has ticked.

const AREAS = ["social", "language", "cognitive", "movement"] as const;

function Stage({
  stage,
  title,
  left,
  open,
  done,
  busy,
  onToggle,
  testId,
  children,
}: {
  stage: DailyStage;
  title: string;
  left: string | null;
  open: boolean;
  done: Set<string>;
  busy: Set<string>;
  onToggle: (item: DailyMilestone) => void;
  testId: string;
  children?: React.ReactNode;
}) {
  const t = useTranslations("daily");
  return (
    <details data-testid={testId} open={open} className="group/stage border-b border-line">
      <summary className="flex min-h-14 cursor-pointer list-none items-center gap-3 py-2 [&::-webkit-details-marker]:hidden">
        <h2 className="min-w-0 flex-1 font-sans text-lg font-semibold leading-snug text-ink">{title}</h2>
        {left && (
          <span data-testid={`${testId}-left`} className="shrink-0 text-sm text-ink-soft">
            {left}
          </span>
        )}
        <ChevronDown
          className="h-5 w-5 shrink-0 text-ink-soft group-open/stage:rotate-180"
          strokeWidth={2}
          aria-hidden
        />
      </summary>
      <div className="pb-5">
        {AREAS.map((area) => {
          const items = stage.items.filter((item) => item.area === area);
          if (items.length === 0) return null;
          return (
            <div key={area} className="mt-3 first:mt-1">
              <h3 className="text-sm font-medium text-ink-soft">{t(`areas.${area}`)}</h3>
              <ul className="mt-1 flex flex-col divide-y divide-line">
                {items.map((item) => (
                  <li key={item.id}>
                    {/* The whole row is the label: a 44 px target for a thumb. */}
                    <label className="flex min-h-11 cursor-pointer items-start gap-3 py-2.5 text-base leading-snug text-ink">
                      <input
                        type="checkbox"
                        className="mt-0.5 h-5 w-5 shrink-0 accent-[var(--color-primary)]"
                        checked={done.has(item.id)}
                        disabled={busy.has(item.id)}
                        onChange={() => onToggle(item)}
                      />
                      <span className={done.has(item.id) ? "text-ink-soft" : undefined}>{item.text}</span>
                    </label>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
        {children}
      </div>
    </details>
  );
}

export function DailyChecklist({
  profileId,
  locale,
  reached,
  coming,
}: {
  profileId: string;
  locale: string;
  reached: DailyStage | null;
  coming: DailyStage | null;
}) {
  const t = useTranslations("daily");
  const [done, setDone] = useState(
    () => new Set([...(reached?.items ?? []), ...(coming?.items ?? [])].filter((i) => i.done).map((i) => i.id)),
  );
  const [busy, setBusy] = useState(() => new Set<string>());
  const [failed, setFailed] = useState(false);
  // Decided once, from what the server sent: a list that closed itself under
  // her thumb at the first tick would be a list she has to open thirteen times.
  const [firstVisit] = useState(() => !(reached?.items.some((i) => i.done) ?? true));

  const flip = (set: Set<string>, id: string, on: boolean) => {
    const next = new Set(set);
    if (on) next.add(id);
    else next.delete(id);
    return next;
  };

  const onToggle = (item: DailyMilestone) => {
    const now = !done.has(item.id);
    setFailed(false);
    setDone((s) => flip(s, item.id, now));
    setBusy((s) => flip(s, item.id, true));
    tickMilestone(profileId, item.id, now, locale)
      .catch(() => {
        setDone((s) => flip(s, item.id, !now));
        setFailed(true);
      })
      .finally(() => setBusy((s) => flip(s, item.id, false)));
  };

  const pending = reached ? reached.items.filter((item) => !done.has(item.id)).length : 0;
  return (
    <div className="mt-6 border-t border-line">
      {/* Announced when it appears: the eyes are on the box, not on this line. */}
      <p role="status" className={failed ? "py-3 text-base text-warning-text" : "sr-only"}>
        {failed ? t("tickFailed") : ""}
      </p>
      {reached && (
        <Stage
          stage={reached}
          title={t("reachedTitle", { at: reached.at })}
          left={t("left", { count: pending })}
          open={firstVisit}
          done={done}
          busy={busy}
          onToggle={onToggle}
          testId="daily-reached"
        >
          {pending > 0 && reached.note && (
            <p data-testid="daily-note" className="mt-4 text-sm leading-relaxed text-ink-soft">
              {reached.note}
            </p>
          )}
        </Stage>
      )}
      {coming && (
        <Stage
          stage={coming}
          title={t("comingTitle", { at: coming.at })}
          left={null}
          open={false}
          done={done}
          busy={busy}
          onToggle={onToggle}
          testId="daily-coming"
        />
      )}
    </div>
  );
}
