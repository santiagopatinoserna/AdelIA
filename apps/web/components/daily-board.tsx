"use client";

import { useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import {
  ArrowRight,
  Blocks,
  Brain,
  Check,
  ChevronDown,
  Heart,
  MessageCircle,
  PersonStanding,
  Plus,
  Syringe,
  X,
  type LucideIcon,
} from "lucide-react";

import { addReminder, deleteReminder, tickMilestone, tickReminder } from "@/lib/api-client-browser";
import type { DailyDTO, DailyMilestone, DailyReminder } from "@/lib/api-endpoints";
import { Link } from "@/lib/navigation";

// Día a día under the child's name (docs/specs/DIA_A_DIA.md): one page, read
// from top to bottom, that answers in order what Santiago asked a parent to
// know (2026-12-21): «qué jugar hoy, qué ya sabe, qué le falta por aprender».
//
//   a game        one, large, with «Otro juego»
//   for today     the reminders either parent wrote, one field to add another
//   at this age   ONE list: a line the child does is filled and ticked, a
//                 line nobody has ticked is an empty ring. What the child
//                 knows and what is left are seen at a glance, in colour and
//                 shape, without opening anything.
//
// The first version of this page put the three behind tabs (2026-12-25) and
// Santiago could not read it: two of his three questions were one tap away,
// behind a label and a number. Now nothing is hidden but the list of the next
// age. The three buttons over the list only narrow it.
//
// One component because everything shares one set of ticks. Nothing is
// written by a model, and nothing judges: an empty ring is a line nobody has
// ticked, and the list says so.
//
// A tick or a reminder shows at once and is undone if the request fails, with
// a line that says so: a row that looks ticked and was never saved is a note
// the parent believes they have.

const AREAS = ["social", "language", "cognitive", "movement"] as const;
const AREA_ICON: Record<(typeof AREAS)[number], LucideIcon> = {
  social: Heart,
  language: MessageCircle,
  cognitive: Brain,
  movement: PersonStanding,
};
type Show = "all" | "knows" | "learn";

// The box that holds the rows of one group: one border for the group, a
// hairline between rows. Thirteen boxed rows read as thirteen cards.
const GROUP = "overflow-hidden rounded-lg border border-line divide-y divide-line";

// One line to tick. The real checkbox covers the whole row, invisible: the
// thumb, the keyboard and a screen reader all get the native control, and the
// ring and the fill are drawn from its state.
function Row({
  checked,
  disabled,
  flat,
  onChange,
  children,
}: {
  checked: boolean;
  disabled?: boolean;
  /** The row sits beside another control: its parent carries the tint. */
  flat?: boolean;
  onChange: () => void;
  children: React.ReactNode;
}) {
  return (
    <label
      className={`relative flex min-h-14 cursor-pointer items-center gap-3 px-4 py-3 text-base leading-snug text-ink transition-colors duration-150 has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:-outline-offset-2 has-[:focus-visible]:outline-[var(--color-focus)] ${
        flat ? "" : checked ? "bg-primary-tint" : "bg-surface"
      }`}
    >
      <input
        type="checkbox"
        className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
        checked={checked}
        disabled={disabled}
        onChange={onChange}
      />
      <span
        aria-hidden
        className={`grid h-7 w-7 shrink-0 place-items-center rounded-full border-2 transition-colors duration-150 ${
          checked ? "border-primary-text bg-primary-text text-surface" : "border-line-control"
        }`}
      >
        <Check
          className={`h-4 w-4 transition-transform duration-150 ${checked ? "scale-100" : "scale-0"}`}
          strokeWidth={3}
        />
      </span>
      <span className="min-w-0 flex-1">{children}</span>
    </label>
  );
}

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
        const Icon = AREA_ICON[area];
        return (
          <div key={area} className="mt-8 first:mt-5">
            <h3 className="flex items-center gap-2 font-sans text-base font-semibold text-ink">
              <Icon className="h-5 w-5 shrink-0 text-primary-text" strokeWidth={2} aria-hidden />
              {t(`areas.${area}`)}
            </h3>
            <ul className={`mt-2 ${GROUP}`}>
              {inArea.map((item) => (
                <li key={item.id}>
                  <Row checked={done.has(item.id)} disabled={busy.has(item.id)} onChange={() => onToggle(item)}>
                    {item.text}
                  </Row>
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
  const [text, setText] = useState("");
  const [time, setTime] = useState("");
  const [everyDay, setEveryDay] = useState(false);
  const [sending, setSending] = useState(false);
  const [flagged, setFlagged] = useState(false);
  const timeId = useId();
  const fieldRef = useRef<HTMLInputElement>(null);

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
    if (!what) {
      // «+» with nothing typed is «I want to add one»: put the cursor there.
      fieldRef.current?.focus();
      return;
    }
    if (sending) return;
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
      })
      .catch((error: Error) => {
        if (error.message === "red_flag") setFlagged(true);
        else onFailed(t("todoFailed"));
      })
      .finally(() => setSending(false));
  };

  const writing = text.trim().length > 0;
  return (
    <section aria-labelledby="daily-todo-title" data-testid="daily-todo" className="mt-10">
      <h2 id="daily-todo-title" className="font-sans text-section font-semibold text-ink">
        {t("todoTitle")}
      </h2>
      {(items.length > 0 || vaccines) && (
        <ul className={`mt-3 ${GROUP}`}>
          {items.map((item) => (
            <li
              key={item.id}
              className={`flex items-center transition-colors duration-150 ${item.done ? "bg-primary-tint" : "bg-surface"}`}
            >
              <div className="min-w-0 flex-1">
                <Row flat checked={item.done} onChange={() => tick(item)}>
                  <span className={item.done ? "line-through" : undefined}>{item.text}</span>
                  {(item.time || item.repeat === "daily") && (
                    <span className="ml-2 whitespace-nowrap text-sm tabular-nums text-ink-soft">
                      {[item.time, item.repeat === "daily" ? t("everyDay") : null].filter(Boolean).join(" · ")}
                    </span>
                  )}
                  {item.note && <span className="mt-1 block text-sm text-ink-soft">{item.note}</span>}
                </Row>
              </div>
              <button
                type="button"
                className="ad-btn ad-btn-icon mr-1 shrink-0 border-transparent bg-transparent text-ink-soft shadow-none"
                aria-label={t("todoDelete", { what: item.text })}
                onClick={() => remove(item)}
              >
                <X className="h-4 w-4" strokeWidth={2} aria-hidden />
              </button>
            </li>
          ))}
          {vaccines && (
            <li data-testid="daily-vaccines" className="flex min-h-14 items-center gap-3 bg-surface px-4 py-3 text-base text-ink">
              <span aria-hidden className="grid h-7 w-7 shrink-0 place-items-center">
                <Syringe className="h-5 w-5 text-ink-soft" strokeWidth={1.9} />
              </span>
              <span className="min-w-0 flex-1">{vaccines}</span>
              {/* 44 px for the thumb inside the row's 56 (it was 24): the
                  padding is taken back by a margin, so the row keeps its
                  height and the word its place. */}
              <Link
                href="/dashboard"
                data-testid="daily-vaccines-link"
                className="ad-tap-inline -mx-2 shrink-0 px-2 font-medium text-primary-text underline"
              >
                <span>{t("vaccinesCta")}</span>
              </Link>
            </li>
          )}
        </ul>
      )}

      {/* One field, always there: writing a reminder is typing it and Enter.
          The hour and «todos los días» appear once there is something typed. */}
      <form onSubmit={submit} className="mt-3">
        <div className="flex items-center gap-2">
          <input
            ref={fieldRef}
            data-testid="daily-todo-field"
            aria-label={t("todoWhat")}
            className="block min-h-12 min-w-0 flex-1 rounded-lg border border-line bg-surface px-4 text-base text-ink placeholder:text-ink-soft"
            value={text}
            maxLength={80}
            enterKeyHint="done"
            placeholder={t("todoPlaceholder")}
            onChange={(e) => {
              setText(e.target.value);
              setFlagged(false);
            }}
          />
          <button
            type="submit"
            data-testid="daily-todo-add"
            className="ad-btn ad-btn-primary ad-btn-icon min-h-12 min-w-12 shrink-0 rounded-lg"
            aria-label={t("todoSave")}
            disabled={sending}
          >
            <Plus className="h-5 w-5" strokeWidth={2.2} aria-hidden />
          </button>
        </div>
        {writing && (
          <div data-testid="daily-todo-options" className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2">
            <label htmlFor={timeId} className="flex min-h-11 items-center gap-2 text-base text-ink">
              {t("todoTime")}
              <input
                id={timeId}
                type="time"
                className="min-h-11 rounded-lg border border-line-control bg-surface px-2 text-base text-ink"
                value={time}
                onChange={(e) => setTime(e.target.value)}
              />
            </label>
            <label className="flex min-h-11 cursor-pointer items-center gap-2 text-base text-ink">
              <input
                type="checkbox"
                className="h-5 w-5 accent-[var(--color-primary)]"
                checked={everyDay}
                onChange={(e) => setEveryDay(e.target.checked)}
              />
              {t("everyDayLabel")}
            </label>
            {/* Said as it is: with an hour and a linked chat it reaches the
                phone; otherwise it is on this page and nowhere else. */}
            <p data-testid="daily-todo-how" className="basis-full text-sm text-ink-soft">
              {telegram ? t("todoHowTelegram") : t("todoHowPage")}{" "}
              {!telegram && (
                <Link href="/dashboard/ingestion/telegram" className="font-medium text-primary-text underline">
                  {t("todoLinkTelegram")}
                </Link>
              )}
            </p>
          </div>
        )}
        {flagged && (
          <p role="alert" data-testid="daily-todo-flag" className="mt-3 text-base text-warning-text">
            {t("todoFlag")}{" "}
            <Link href="/dashboard/preguntar" className="font-medium underline">
              {t("todoFlagCta")}
            </Link>
          </p>
        )}
      </form>
    </section>
  );
}

export function DailyBoard({ day, locale, head }: { day: DailyDTO; locale: string; head?: React.ReactNode }) {
  const t = useTranslations("daily");
  const reached = day.reached?.items ?? [];
  const coming = day.coming?.items ?? [];
  const all = [...day.known_before, ...reached, ...coming];
  const [done, setDone] = useState(() => new Set(all.filter((i) => i.done).map((i) => i.id)));
  const [busy, setBusy] = useState(() => new Set<string>());
  const [failed, setFailed] = useState<string | null>(null);
  const [show, setShowState] = useState<Show>("all");
  const [game, setGame] = useState(0);
  // What was ticked when the list was last narrowed. A line stays where it is
  // while the parent looks at it, ticked or not: one that left the list under
  // the thumb could not be unticked after a slip, and moved every line below
  // it. The counts on the buttons are live; the list settles on the next one.
  const [settled, setSettled] = useState(done);
  const setShow = (next: Show) => {
    setSettled(done);
    setShowState(next);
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

  const knowsCount = all.filter((item) => done.has(item.id)).length;
  const pending = reached.filter((item) => !done.has(item.id)).length;
  // «Ya sabe» is everything ticked for this child, from any list; «Por
  // aprender» and «Todo» are the list of the age reached.
  const shown =
    show === "knows"
      ? all.filter((item) => settled.has(item.id))
      : show === "learn"
        ? reached.filter((item) => !settled.has(item.id))
        : reached;
  const filters: { id: Show; label: string; count: number }[] = [
    { id: "all", label: t("filterAll"), count: reached.length },
    { id: "knows", label: t("tabKnows"), count: knowsCount },
    { id: "learn", label: t("tabLearn"), count: pending },
  ];
  const current = day.play.length > 0 ? day.play[game % day.play.length] : null;

  // Two columns from lg (December redesign), placed on the page's grid: what
  // is for today on the left (the age, the two counts, the game, the
  // reminders) and the list of the age on the right, beside it instead of a
  // screen below. The DOM order is the phone's, top to bottom, so nothing
  // moves on a phone.
  return (
    <>
      <div className="min-w-0 lg:col-start-1 lg:row-start-2">
      {head}
      {/* Announced when it appears: the eyes are on the row, not on this line. */}
      <p role="status" className={failed ? "mt-4 rounded-lg bg-warning-tint px-3 py-2 text-base text-warning-text" : "sr-only"}>
        {failed ?? ""}
      </p>

      {/* The two answers a parent came for, on the first screen and live:
          how many lines are ticked and how many are not, each a way down. */}
      {day.reached && (
        <p data-testid="daily-glance" className="mt-4 flex gap-2 text-base">
          {(
            [
              ["knows", knowsCount, t("tabKnows")],
              ["learn", pending, t("tabLearn")],
            ] as const
          ).map(([id, count, label]) => (
            <a
              key={id}
              href="#daily-reached"
              onClick={() => setShow(id)}
              className={`flex min-h-12 flex-auto items-center gap-2 whitespace-nowrap rounded-lg border px-3 text-ink ${
                id === "knows" && count > 0 ? "border-primary-tint-line bg-primary-tint" : "border-line bg-surface"
              }`}
            >
              {/* The same two marks as the rows below: filled is ticked, a
                  ring is not. With nothing ticked there is no filled mark. */}
              <span
                aria-hidden
                className={`grid h-5 w-5 shrink-0 place-items-center rounded-full border-2 ${
                  id === "knows" && count > 0 ? "border-primary-text bg-primary-text text-surface" : "border-line-control"
                }`}
              >
                {id === "knows" && count > 0 && <Check className="h-3 w-3" strokeWidth={3.5} />}
              </span>
              <span className="text-lg font-semibold tabular-nums">{count}</span>
              <span>{label}</span>
            </a>
          ))}
        </p>
      )}

      {current && (
        <section
          aria-labelledby="daily-play-title"
          data-testid="daily-play"
          data-idea={current.id}
          className="mt-5 rounded-lg border border-primary-tint-line bg-primary-tint p-5"
        >
          <h2 id="daily-play-title" className="flex items-center gap-2 font-sans text-section font-semibold text-ink">
            <Blocks className="h-6 w-6 shrink-0 text-primary-text" strokeWidth={2} aria-hidden />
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
                {t("playAnother")}
                <ArrowRight className="h-4 w-4" strokeWidth={2} aria-hidden />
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
      </div>

      <div className="min-w-0 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:pt-1.5">
      {day.reached && (
        <section
          id="daily-reached"
          aria-labelledby="daily-reached-title"
          data-testid="daily-reached"
          className="mt-10 scroll-mt-20 lg:mt-0"
        >
          <h2 id="daily-reached-title" className="font-sans text-section font-semibold text-ink">
            {t("reachedTitle", { at: day.reached.at })}
          </h2>
          <p className="mt-1 text-sm text-ink-soft">{t("learnHint")}</p>
          <div role="group" aria-label={t("filterLabel")} className="mt-4 flex gap-1 rounded-lg border border-line bg-surface p-1">
            {filters.map((f) => (
              <button
                key={f.id}
                type="button"
                aria-pressed={show === f.id}
                data-testid={`daily-show-${f.id}`}
                onClick={() => setShow(f.id)}
                className={`flex min-h-11 flex-auto items-center justify-center gap-1.5 whitespace-nowrap rounded-[calc(var(--radius-lg)-0.3rem)] px-2 text-sm leading-tight text-ink transition-colors duration-150 ${
                  show === f.id ? "bg-primary-tint font-semibold" : "font-medium"
                }`}
              >
                {f.label}
                <span data-testid={`daily-count-${f.id}`} className="tabular-nums">
                  {f.count}
                </span>
              </button>
            ))}
          </div>
          {shown.length === 0 ? (
            <p data-testid="daily-empty" className="mt-5 text-base text-ink">
              {show === "knows" ? t("knowsEmpty") : t("allTicked")}
            </p>
          ) : (
            <Lines items={shown} done={done} busy={busy} onToggle={onToggle} />
          )}
          {pending > 0 && show !== "knows" && day.reached.note && (
            <p data-testid="daily-note" className="mt-5 text-[0.9375rem] leading-relaxed text-ink">
              {day.reached.note}
            </p>
          )}
        </section>
      )}

      {day.coming && (
        <details data-testid="daily-coming" open={!day.reached} className={`group/stage mt-8 border-y border-line ${day.reached ? "" : "lg:mt-0"}`}>
          <summary className="flex min-h-14 cursor-pointer list-none items-center gap-3 py-2 [&::-webkit-details-marker]:hidden">
            <h2 className="min-w-0 flex-1 font-sans text-lg font-semibold leading-snug text-ink">
              {t("comingTitle", { at: day.coming.at })}
            </h2>
            <ChevronDown
              className="h-5 w-5 shrink-0 text-ink-soft transition-transform duration-150 group-open/stage:rotate-180"
              strokeWidth={2}
              aria-hidden
            />
          </summary>
          <div className="pb-5">
            <Lines items={coming} done={done} busy={busy} onToggle={onToggle} />
          </div>
        </details>
      )}

      {(day.reached || day.coming) && (
        <p className="mt-4 text-sm text-ink-soft">
          {t("tickHint")} {t("tellMore")}{" "}
          {/* A word at the end of a sentence, 18 px tall, was the target
              (usability run, 2026-12-26): the band around it is 44 and the
              line does not see it. Wider by 8 px a side, since «Tell me» was
              45 wide. */}
          <Link
            href="/dashboard"
            data-testid="daily-tell-more"
            className="ad-tap-inline -mx-2 px-2 font-medium text-primary-text underline"
          >
            <span>{t("tellMoreCta")}</span>
          </Link>
        </p>
      )}

      {day.tip && (
        <section aria-labelledby="daily-tip-title" data-testid="daily-tip" data-idea={day.tip.id} className="mt-10">
          <h2 id="daily-tip-title" className="font-sans text-section font-semibold text-ink">
            {t("tipTitle")}
          </h2>
          <p className="mt-2 text-pretty text-base leading-relaxed text-ink">{day.tip.text}</p>
        </section>
      )}
      </div>
    </>
  );
}
