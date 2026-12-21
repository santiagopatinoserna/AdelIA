"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { tickMilestone } from "@/lib/api-client-browser";
import type { DailyMilestone, DailyStage } from "@/lib/api-endpoints";

// The two lists of Día a día (docs/specs/DIA_A_DIA.md): the one her child has
// reached and the one that comes next. Each line is a real checkbox whose
// label is CDC's sentence; ticking it is how she tells AdelIA «ya lo hace»,
// and the API keeps it as a note (POST /daily/milestones).
//
// The tick shows at once and is undone if the request fails, with a line that
// says so: a box that looks ticked and was never saved is a note she believes
// she has. Both lists live in one component because the sentence about her
// pediatrician under the first one depends on what is ticked now, not on what
// was ticked when the page was drawn.
//
// Nothing here judges. An unticked line is a line she has not ticked.

const AREAS = ["social", "language", "cognitive", "movement"] as const;

function Stage({
  stage,
  title,
  done,
  busy,
  onToggle,
  testId,
}: {
  stage: DailyStage;
  title: string;
  done: Set<string>;
  busy: Set<string>;
  onToggle: (item: DailyMilestone) => void;
  testId: string;
}) {
  const t = useTranslations("daily");
  return (
    <section aria-labelledby={`${testId}-title`} data-testid={testId} className="mt-8">
      <h2 id={`${testId}-title`} className="font-sans text-lg font-semibold leading-snug text-ink">
        {title}
      </h2>
      {AREAS.map((area) => {
        const items = stage.items.filter((item) => item.area === area);
        if (items.length === 0) return null;
        return (
          <div key={area} className="mt-4">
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
    </section>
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

  const pending = reached?.items.some((item) => !done.has(item.id)) ?? false;
  return (
    <>
      {/* Announced when it appears: she is looking at the box, not at this line. */}
      <p role="status" className={failed ? "mt-4 text-base text-warning-text" : "sr-only"}>
        {failed ? t("tickFailed") : ""}
      </p>
      {reached && (
        <>
          <Stage
            stage={reached}
            title={t("reachedTitle", { at: reached.at })}
            done={done}
            busy={busy}
            onToggle={onToggle}
            testId="daily-reached"
          />
          {pending && reached.note && (
            <p data-testid="daily-note" className="mt-4 text-sm leading-relaxed text-ink-soft">
              {reached.note}
            </p>
          )}
        </>
      )}
      {coming && (
        <Stage
          stage={coming}
          title={t("comingTitle", { at: coming.at })}
          done={done}
          busy={busy}
          onToggle={onToggle}
          testId="daily-coming"
        />
      )}
    </>
  );
}
