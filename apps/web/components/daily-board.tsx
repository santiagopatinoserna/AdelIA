"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { Bell, Check, ChevronDown, Lightbulb, Plus, Shuffle, Syringe, Trash2 } from "lucide-react";

import { addReminder, deleteReminder, tickMilestone, tickReminder } from "@/lib/api-client-browser";
import type { DailyDTO, DailyMilestone, DailyReminder } from "@/lib/api-endpoints";
import { Link } from "@/lib/navigation";

// Día a día under the child's name (docs/specs/DIA_A_DIA.md). Three tabs, one
// for each thing Santiago asked a parent to know (2026-12-21): «qué jugar hoy,
// qué ya sabe, qué le falta por aprender».
//
//   Hoy          a game to play now, what has to be done today, one piece of advice
//   Ya sabe      every line a parent has ticked for this child
//   Por aprender the lines of the age reached that nobody has ticked, and the next list
//
// One component because the three share one set of ticks: a line ticked under
// «Por aprender» counts under «Ya sabe» at once and is listed there on the
// next visit to that tab. Nothing is written by a model, and nothing judges: «Por aprender»
// is what is not ticked, and the tab says so.
//
// A tick or a reminder shows at once and is undone if the request fails, with
// a line that says so: a box that looks ticked and was never saved is a note
// the parent believes they have.

const AREAS = ["social", "language", "cognitive", "movement"] as const;
type Tab = "today" | "knows" | "learn";

function Lines({
  items,
  done,
  busy,
  onToggle,
}: {
  items: DailyMilestone[];
  done: Set<string>;
  busy: Set<string>;
  onToggle: (item: DailyMilestone) => void;
}) {
  const t = useTranslations("daily");
  return (
    <>
      {AREAS.map((area) => {
        const inArea = items.filter((item) => item.area === area);
        if (inArea.length === 0) return null;
        return (
          <div key={area} className="mt-4 first:mt-1">
            <h3 className="text-sm font-medium text-ink-soft">{t(`areas.${area}`)}</h3>
            <ul className="mt-1 flex flex-col divide-y divide-line">
              {inArea.map((item) => (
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
                    <span>{item.text}</span>
                  </label>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </>
  );
}

function Todo({
  profileId,
  locale,
  initial,
  telegram,
  vaccines,
  onFailed,
}: {
  profileId: string;
  locale: string;
  initial: DailyReminder[];
  telegram: boolean;
  vaccines: string | null;
  onFailed: (message: string | null) => void;
}) {
  const t = useTranslations("daily");
  const [items, setItems] = useState(initial);
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const [time, setTime] = useState("");
  const [everyDay, setEveryDay] = useState(false);
  const [sending, setSending] = useState(false);
  const [flagged, setFlagged] = useState(false);
  const textId = useId();
  const timeId = useId();

  const tick = (item: DailyReminder) => {
    const now = !item.done;
    onFailed(null);
    const set = (value: boolean) =>
      setItems((list) => list.map((r) => (r.id === item.id ? { ...r, done: value } : r)));
    set(now);
    tickReminder(item.id, now).catch(() => {
      set(!now);
      onFailed(t("tickFailed"));
    });
  };

  const remove = (item: DailyReminder) => {
    onFailed(null);
    const before = items;
    setItems((list) => list.filter((r) => r.id !== item.id));
    deleteReminder(item.id).catch(() => {
      setItems(before);
      onFailed(t("tickFailed"));
    });
  };

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const what = text.trim();
    if (!what || sending) return;
    setSending(true);
    setFlagged(false);
    onFailed(null);
    addReminder({
      profile_id: profileId,
      text: what,
      time: time || null,
      repeat: everyDay ? "daily" : "once",
      locale,
    })
      .then((item) => {
        // With an hour first, by hour, then the rest: the order the API gives.
        setItems((list) =>
          [...list, item].sort((a, b) =>
            a.time && b.time ? a.time.localeCompare(b.time) : a.time ? -1 : b.time ? 1 : 0,
          ),
        );
        setText("");
        setTime("");
        setEveryDay(false);
        setAdding(false);
      })
      .catch((error: Error) => {
        if (error.message === "red_flag") setFlagged(true);
        else onFailed(t("todoFailed"));
      })
      .finally(() => setSending(false));
  };

  return (
    <section aria-labelledby="daily-todo-title" data-testid="daily-todo" className="mt-8">
      <h2 id="daily-todo-title" className="font-sans text-lg font-semibold text-ink">
        {t("todoTitle")}
      </h2>
      {items.length === 0 && !vaccines && <p className="mt-1 text-base text-ink-soft">{t("todoEmpty")}</p>}
      <ul className="mt-1 flex flex-col divide-y divide-line">
        {items.map((item) => (
          <li key={item.id} className="flex items-start gap-1">
            <label className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-start gap-3 py-2.5 text-base leading-snug text-ink">
              <input
                type="checkbox"
                className="mt-0.5 h-5 w-5 shrink-0 accent-[var(--color-primary)]"
                checked={item.done}
                onChange={() => tick(item)}
              />
              <span className="min-w-0">
                <span className={item.done ? "text-ink-soft line-through" : undefined}>{item.text}</span>
                <span className="ml-2 text-sm text-ink-soft">
                  {[item.time, item.repeat === "daily" ? t("everyDay") : null].filter(Boolean).join(" · ")}
                </span>
                {item.note && <span className="mt-1 block text-sm text-ink-soft">{item.note}</span>}
              </span>
            </label>
            <button
              type="button"
              className="ad-btn ad-btn-icon shrink-0 border-transparent text-ink-soft"
              aria-label={t("todoDelete", { what: item.text })}
              onClick={() => remove(item)}
            >
              <Trash2 className="h-4 w-4" strokeWidth={1.9} aria-hidden />
            </button>
          </li>
        ))}
        {vaccines && (
          <li data-testid="daily-vaccines" className="flex items-start gap-3 py-2.5 text-base leading-snug text-ink">
            <Syringe className="mt-0.5 h-5 w-5 shrink-0 text-ink-soft" strokeWidth={1.9} aria-hidden />
            <span>{vaccines}</span>
          </li>
        )}
      </ul>

      {adding ? (
        <form onSubmit={submit} className="ad-card mt-3 flex flex-col gap-3 p-4">
          <div>
            <label htmlFor={textId} className="text-sm font-medium text-ink">
              {t("todoWhat")}
            </label>
            <input
              id={textId}
              className="mt-1 block min-h-11 w-full rounded-lg border border-line-control bg-surface px-3 text-base text-ink"
              value={text}
              maxLength={80}
              autoFocus
              placeholder={t("todoPlaceholder")}
              onChange={(e) => setText(e.target.value)}
            />
          </div>
          <div className="flex flex-wrap items-end gap-x-5 gap-y-3">
            <div>
              <label htmlFor={timeId} className="text-sm font-medium text-ink">
                {t("todoTime")}
              </label>
              <input
                id={timeId}
                type="time"
                className="mt-1 block min-h-11 rounded-lg border border-line-control bg-surface px-3 text-base text-ink"
                value={time}
                onChange={(e) => setTime(e.target.value)}
              />
            </div>
            <label className="flex min-h-11 cursor-pointer items-center gap-2 text-base text-ink">
              <input
                type="checkbox"
                className="h-5 w-5 accent-[var(--color-primary)]"
                checked={everyDay}
                onChange={(e) => setEveryDay(e.target.checked)}
              />
              {t("everyDayLabel")}
            </label>
          </div>
          {flagged && (
            <p role="alert" data-testid="daily-todo-flag" className="text-base text-warning-text">
              {t("todoFlag")}{" "}
              <Link href="/dashboard/preguntar" className="font-medium underline">
                {t("todoFlagCta")}
              </Link>
            </p>
          )}
          <div className="flex gap-2">
            <button type="submit" className="ad-btn ad-btn-primary" disabled={!text.trim() || sending}>
              {t("todoSave")}
            </button>
            <button type="button" className="ad-btn ad-btn-ghost" onClick={() => setAdding(false)}>
              {t("todoCancel")}
            </button>
          </div>
        </form>
      ) : (
        <button type="button" className="ad-btn ad-btn-ghost mt-3" onClick={() => setAdding(true)}>
          <Plus className="h-4 w-4" strokeWidth={2} aria-hidden />
          {t("todoAdd")}
        </button>
      )}
      {/* Said as it is: with an hour and a linked chat it reaches the phone;
          otherwise it is on this page and nowhere else. */}
      <p data-testid="daily-todo-how" className="mt-3 flex items-start gap-2 text-sm text-ink-soft">
        <Bell className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.9} aria-hidden />
        <span>
          {telegram ? t("todoHowTelegram") : t("todoHowPage")}{" "}
          {!telegram && (
            <Link href="/dashboard/ingestion/telegram" className="font-medium text-primary-text underline">
              {t("todoLinkTelegram")}
            </Link>
          )}
        </span>
      </p>
    </section>
  );
}

export function DailyBoard({ day, locale }: { day: DailyDTO; locale: string }) {
  const t = useTranslations("daily");
  const all = [...day.known_before, ...(day.reached?.items ?? []), ...(day.coming?.items ?? [])];
  const [done, setDone] = useState(() => new Set(all.filter((i) => i.done).map((i) => i.id)));
  const [busy, setBusy] = useState(() => new Set<string>());
  const [failed, setFailed] = useState<string | null>(null);
  const [tab, setTabState] = useState<Tab>("today");
  const [game, setGame] = useState(0);
  // What was ticked when the tab was opened. A line stays where it is while
  // the parent is on the tab, ticked or not: one that left the list under the
  // thumb could not be unticked after a slip, and moved every line below it.
  // The counts on the tabs are live; the lists settle on the next visit.
  const [settled, setSettled] = useState(done);
  const setTab = (next: Tab) => {
    setSettled(done);
    setTabState(next);
  };

  const flip = (set: Set<string>, id: string, on: boolean) => {
    const next = new Set(set);
    if (on) next.add(id);
    else next.delete(id);
    return next;
  };
  const onToggle = (item: DailyMilestone) => {
    const now = !done.has(item.id);
    setFailed(null);
    setDone((s) => flip(s, item.id, now));
    setBusy((s) => flip(s, item.id, true));
    tickMilestone(day.profile_id, item.id, now, locale)
      .catch(() => {
        setDone((s) => flip(s, item.id, !now));
        setFailed(t("tickFailed"));
      })
      .finally(() => setBusy((s) => flip(s, item.id, false)));
  };

  const knows = all.filter((item) => settled.has(item.id));
  const toLearn = (day.reached?.items ?? []).filter((item) => !settled.has(item.id));
  const ahead = (day.coming?.items ?? []).filter((item) => !settled.has(item.id));
  const pending = (day.reached?.items ?? []).filter((item) => !done.has(item.id)).length;
  const lists = Boolean(day.reached || day.coming);
  const tabs: { id: Tab; label: string; count: number | null }[] = [
    { id: "today", label: t("tabToday"), count: null },
    ...(lists
      ? [
          { id: "knows" as const, label: t("tabKnows"), count: all.filter((i) => done.has(i.id)).length },
          { id: "learn" as const, label: t("tabLearn"), count: pending },
        ]
      : []),
  ];
  const onKey = (event: React.KeyboardEvent) => {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const next = tabs[(tabs.findIndex((x) => x.id === tab) + step + tabs.length) % tabs.length];
    setTab(next.id);
    document.getElementById(`daily-tab-${next.id}`)?.focus();
  };
  const current = day.play.length > 0 ? day.play[game % day.play.length] : null;

  return (
    <div className="mt-6">
      {tabs.length > 1 && (
        <div
          role="tablist"
          aria-label={t("tabsLabel")}
          onKeyDown={onKey}
          className="grid grid-cols-3 gap-1 rounded-xl bg-surface-2 p-1"
        >
          {tabs.map((x) => (
            <button
              key={x.id}
              id={`daily-tab-${x.id}`}
              type="button"
              role="tab"
              aria-selected={tab === x.id}
              aria-controls={`daily-panel-${x.id}`}
              tabIndex={tab === x.id ? 0 : -1}
              onClick={() => setTab(x.id)}
              className={`flex min-h-11 items-center justify-center gap-1.5 rounded-lg px-2 text-sm font-semibold ${
                tab === x.id ? "bg-surface text-ink shadow-sm" : "text-ink-soft"
              }`}
            >
              {x.label}
              {x.count !== null && (
                <span data-testid={`daily-count-${x.id}`} className="font-normal tabular-nums">
                  {x.count}
                </span>
              )}
            </button>
          ))}
        </div>
      )}

      {/* Announced when it appears: the eyes are on the box, not on this line. */}
      <p role="status" className={failed ? "mt-3 text-base text-warning-text" : "sr-only"}>
        {failed ?? ""}
      </p>

      <div
        id="daily-panel-today"
        role={tabs.length > 1 ? "tabpanel" : undefined}
        aria-labelledby={tabs.length > 1 ? "daily-tab-today" : undefined}
        hidden={tab !== "today"}
      >
        {current && (
          <section
            aria-labelledby="daily-play-title"
            data-testid="daily-play"
            data-idea={current.id}
            className="ad-card mt-5 p-5"
          >
            <h2
              id="daily-play-title"
              className="font-sans text-sm font-semibold uppercase tracking-wide text-primary-text"
            >
              {t("playTitle")}
            </h2>
            <p aria-live="polite" className="mt-2 text-lg leading-relaxed text-ink">
              {current.text}
            </p>
            {day.play.length > 1 && (
              <div className="mt-4 flex items-center gap-3">
                <button
                  type="button"
                  className="ad-btn ad-btn-ghost"
                  onClick={() => setGame((n) => (n + 1) % day.play.length)}
                >
                  <Shuffle className="h-4 w-4" strokeWidth={2} aria-hidden />
                  {t("playAnother")}
                </button>
                <span className="text-sm tabular-nums text-ink-soft">
                  {t("playOf", { n: (game % day.play.length) + 1, total: day.play.length })}
                </span>
              </div>
            )}
          </section>
        )}
        <Todo
          profileId={day.profile_id}
          locale={locale}
          initial={day.todo}
          telegram={day.telegram}
          vaccines={day.vaccines}
          onFailed={setFailed}
        />
        {day.tip && (
          <section aria-labelledby="daily-tip-title" data-testid="daily-tip" data-idea={day.tip.id} className="mt-8">
            <h2 id="daily-tip-title" className="flex items-center gap-2 font-sans text-lg font-semibold text-ink">
              <Lightbulb className="h-5 w-5 shrink-0 text-ink-soft" strokeWidth={1.9} aria-hidden />
              {t("tipTitle")}
            </h2>
            <p className="mt-1 text-base leading-relaxed text-ink">{day.tip.text}</p>
          </section>
        )}
      </div>

      {lists && (
        <>
          <div id="daily-panel-knows" role="tabpanel" aria-labelledby="daily-tab-knows" hidden={tab !== "knows"}>
            <p className="mt-5 text-sm text-ink-soft">{t("knowsHint")}</p>
            {knows.length === 0 ? (
              <p data-testid="daily-knows-empty" className="mt-4 text-base text-ink">
                {t("knowsEmpty")}{" "}
                <button type="button" className="font-medium text-primary-text underline" onClick={() => setTab("learn")}>
                  {t("knowsEmptyCta")}
                </button>
              </p>
            ) : (
              <div className="mt-3">
                <Lines items={knows} done={done} busy={busy} onToggle={onToggle} />
              </div>
            )}
          </div>

          <div id="daily-panel-learn" role="tabpanel" aria-labelledby="daily-tab-learn" hidden={tab !== "learn"}>
            {day.reached && (
              <section data-testid="daily-reached" className="mt-5">
                <h2 className="font-sans text-lg font-semibold leading-snug text-ink">
                  {t("reachedTitle", { at: day.reached.at })}
                </h2>
                <p className="mt-1 text-sm text-ink-soft">{t("learnHint")}</p>
                {toLearn.length === 0 ? (
                  <p data-testid="daily-all-ticked" className="mt-3 flex items-center gap-2 text-base text-ink">
                    <Check className="h-5 w-5 shrink-0 text-primary-text" strokeWidth={2} aria-hidden />
                    {t("allTicked")}
                  </p>
                ) : (
                  <>
                    <Lines items={toLearn} done={done} busy={busy} onToggle={onToggle} />
                    {pending > 0 && day.reached.note && (
                      <p data-testid="daily-note" className="mt-4 text-sm leading-relaxed text-ink-soft">
                        {day.reached.note}
                      </p>
                    )}
                  </>
                )}
              </section>
            )}
            {day.coming && (
              <details
                data-testid="daily-coming"
                open={!day.reached}
                className="group/stage mt-5 border-y border-line"
              >
                <summary className="flex min-h-14 cursor-pointer list-none items-center gap-3 py-2 [&::-webkit-details-marker]:hidden">
                  <h2 className="min-w-0 flex-1 font-sans text-lg font-semibold leading-snug text-ink">
                    {t("comingTitle", { at: day.coming.at })}
                  </h2>
                  <ChevronDown
                    className="h-5 w-5 shrink-0 text-ink-soft group-open/stage:rotate-180"
                    strokeWidth={2}
                    aria-hidden
                  />
                </summary>
                <div className="pb-5">
                  <Lines items={ahead} done={done} busy={busy} onToggle={onToggle} />
                </div>
              </details>
            )}
            <p className="mt-3 text-sm text-ink-soft">{t("tickHint")}</p>
            <p className="mt-6 text-base text-ink">
              {t("tellMore")}{" "}
              <Link href="/dashboard" className="font-medium text-primary-text underline">
                {t("tellMoreCta")}
              </Link>
            </p>
          </div>
        </>
      )}
    </div>
  );
}
