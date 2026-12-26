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
  PencilLine,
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
//
// «Hay que leer demasiado» (Santiago, 2026-12-26; docs/specs/MENOS_LEER_2026-12.md):
// the page was 2,810 px on a phone, most of it the thirteen lines of the list
// open and three sentences on how to use it. Now nothing explains a control
// (no «Toca lo que ya hace», no «lo que marcas queda anotado»), and the list
// is read in four rows, one per area, each with a mark per line and «2 de 3»;
// a row opens to tick its lines, and the three buttons over it open every
// area, narrowed. What the CDC say stays whole and in sight: the sentence
// about the pediatrician under the list, the advice of the day (one of them
// is «no lo zarandees nunca») and, under everything, what the lists are not
// and whose words they are.

const AREAS = ["social", "language", "cognitive", "movement"] as const;
const AREA_ICON: Record<(typeof AREAS)[number], LucideIcon> = {
  social: Heart,
  language: MessageCircle,
  cognitive: Brain,
  movement: PersonStanding,
};
type Show = "knows" | "learn";
type Area = (typeof AREAS)[number];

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
      className={`relative flex min-h-12 cursor-pointer items-center gap-3 px-4 py-2.5 text-base leading-snug text-ink transition-colors duration-150 has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:-outline-offset-2 has-[:focus-visible]:outline-[var(--color-focus)] ${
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

// One mark per line of an area, as the rows draw it: filled is ticked, a ring
// is not. Past eight a mark is too small to count, and the number says it.
function Marks({ items, done }: { items: DailyMilestone[]; done: Set<string> }) {
  if (items.length > 8) return null;
  return (
    <span aria-hidden className="flex shrink-0 gap-1">
      {items.map((item) => (
        <span
          key={item.id}
          className={`h-2 w-2 rounded-full ${done.has(item.id) ? "bg-primary-text" : "border-[1.5px] border-line-control"}`}
        />
      ))}
    </span>
  );
}

function Lines({
  items,
  done,
  busy,
  onToggle,
  open,
  onOpen,
}: {
  items: DailyMilestone[];
  done: Set<string>;
  busy: Set<string>;
  onToggle: (item: DailyMilestone) => void;
  /** Folded by area: which areas are open. Without it every area is open. */
  open?: Set<Area>;
  onOpen?: (area: Area, isOpen: boolean) => void;
}) {
  const t = useTranslations("daily");
  const rows = (inArea: DailyMilestone[]) =>
    inArea.map((item) => (
      <li key={item.id}>
        <Row checked={done.has(item.id)} disabled={busy.has(item.id)} onChange={() => onToggle(item)}>
          {item.text}
        </Row>
      </li>
    ));

  if (open && onOpen) {
    const shownAreas = AREAS.filter((area) => items.some((item) => item.area === area));
    return (
      <ul className={`mt-4 ${GROUP}`}>
        {shownAreas.map((area) => {
          const inArea = items.filter((item) => item.area === area);
          const ticked = inArea.filter((item) => done.has(item.id)).length;
          const Icon = AREA_ICON[area];
          return (
            <li key={area}>
              <details
                data-testid="daily-area"
                open={open.has(area)}
                onToggle={(e) => onOpen(area, e.currentTarget.open)}
                className="group/area"
              >
                <summary className="flex min-h-14 cursor-pointer list-none items-center gap-3 bg-surface px-4 py-2 [&::-webkit-details-marker]:hidden">
                  <Icon className="h-5 w-5 shrink-0 text-primary-text" strokeWidth={2} aria-hidden />
                  <h3 className="min-w-0 flex-1 font-sans text-base font-semibold leading-snug text-ink">
                    {t(`areas.${area}`)}
                  </h3>
                  <Marks items={inArea} done={done} />
                  <span
                    aria-hidden
                    data-testid="daily-area-count"
                    className="shrink-0 whitespace-nowrap text-sm tabular-nums text-ink-soft"
                  >
                    {t("areaCount", { n: ticked, total: inArea.length })}
                  </span>
                  <span className="sr-only">{t("areaCountSr", { n: ticked, total: inArea.length })}</span>
                  <ChevronDown
                    className="h-5 w-5 shrink-0 text-ink-soft transition-transform duration-150 group-open/area:rotate-180"
                    strokeWidth={2}
                    aria-hidden
                  />
                </summary>
                <ul className="divide-y divide-line border-t border-line">{rows(inArea)}</ul>
              </details>
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <>
      {AREAS.map((area) => {
        const inArea = items.filter((item) => item.area === area);
        if (inArea.length === 0) return null;
        const Icon = AREA_ICON[area];
        return (
          <div key={area} className="mt-6 first:mt-4">
            <h3 className="flex items-center gap-2 font-sans text-base font-semibold text-ink">
              <Icon className="h-5 w-5 shrink-0 text-primary-text" strokeWidth={2} aria-hidden />
              {t(`areas.${area}`)}
            </h3>
            <ul className={`mt-2 ${GROUP}`}>{rows(inArea)}</ul>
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
    <section aria-labelledby="daily-todo-title" data-testid="daily-todo" className="mt-8">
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
  // Nothing is narrowed when the page opens: the list is its four areas,
  // folded. A count at the top opens every area, narrowed to what it counts.
  const [show, setShowState] = useState<Show | null>(null);
  const [open, setOpen] = useState<Set<Area>>(() => new Set());
  const [game, setGame] = useState(0);
  // What was ticked when the list was last narrowed. A line stays where it is
  // while the parent looks at it, ticked or not: one that left the list under
  // the thumb could not be unticked after a slip, and moved every line below
  // it. The counts on the buttons are live; the list settles on the next one.
  const [settled, setSettled] = useState(done);
  const setShow = (next: Show) => {
    setSettled(done);
    setShowState(next);
    setOpen(new Set(AREAS));
  };
  const onOpen = (area: Area, isOpen: boolean) =>
    setOpen((now) => {
      if (now.has(area) === isOpen) return now;
      const next = new Set(now);
      if (isOpen) next.add(area);
      else next.delete(area);
      return next;
    });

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
  // aprender» and the list un-narrowed are the list of the age reached.
  const shown =
    show === "knows"
      ? all.filter((item) => settled.has(item.id))
      : show === "learn"
        ? reached.filter((item) => !settled.has(item.id))
        : reached;
  // A count at the top, pressed: the list opens there, narrowed; pressed
  // again, or its chip over the list, and the list folds back to its areas.
  const clear = () => {
    setShowState(null);
    setOpen(new Set());
  };
  const pick = (id: Show) => {
    if (show === id) {
      clear();
      return;
    }
    setShow(id);
    const list = document.getElementById("daily-reached");
    const top = list?.getBoundingClientRect().top ?? 0;
    if (list && (top < 0 || top > window.innerHeight * 0.6)) {
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      list.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" });
    }
  };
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
          how many lines are ticked and how many are not. Each is also the
          way to see those lines: pressed, it opens every area of the list
          narrowed to what it counts; pressed again, the list folds back. They
          are the only place the two numbers are written (2026-12-26: the
          same numbers sat again on three buttons over the list). */}
      {day.reached && (
        <div role="group" aria-label={t("filterLabel")} data-testid="daily-glance" className="mt-4 flex gap-2 text-base">
          {(
            [
              ["knows", knowsCount, t("tabKnows")],
              ["learn", pending, t("tabLearn")],
            ] as const
          ).map(([id, count, label]) => {
            const filled = id === "knows" && count > 0;
            const pressed = show === id;
            return (
              <button
                key={id}
                type="button"
                aria-pressed={pressed}
                data-testid={`daily-show-${id}`}
                onClick={() => pick(id)}
                className={`flex min-h-12 flex-auto items-center gap-2 whitespace-nowrap rounded-lg border px-3 text-ink transition-colors duration-150 ${
                  filled ? "border-primary-tint-line bg-primary-tint" : "border-line bg-surface"
                } ${pressed ? "ring-2 ring-inset ring-primary-text" : ""}`}
              >
                {/* The same two marks as the rows below: filled is ticked, a
                    ring is not. With nothing ticked there is no filled mark. */}
                <span
                  aria-hidden
                  className={`grid h-5 w-5 shrink-0 place-items-center rounded-full border-2 ${
                    filled ? "border-primary-text bg-primary-text text-surface" : "border-line-control"
                  }`}
                >
                  {filled && <Check className="h-3 w-3" strokeWidth={3.5} />}
                </span>
                <span data-testid={`daily-count-${id}`} className="text-lg font-semibold tabular-nums">{count}</span>
                <span>{label}</span>
              </button>
            );
          })}
        </div>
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
          className="mt-8 scroll-mt-20 lg:mt-0"
        >
          <h2 id="daily-reached-title" className="font-sans text-section font-semibold text-ink">
            {t("reachedTitle", { at: day.reached.at })}
          </h2>
          {/* Not how to tick (a row says that by being a row) but what an
              empty circle means: never «no lo hace». */}
          <p className="mt-1 text-[0.9375rem] text-ink-soft">{t("learnHint")}</p>
          {/* What the list is narrowed to, and the way back: one chip, there
              only while it is narrowed. */}
          {show && (
            <button
              type="button"
              data-testid="daily-filter-clear"
              aria-label={t("filterClear", { label: show === "knows" ? t("tabKnows") : t("tabLearn") })}
              onClick={clear}
              className="mt-2 inline-flex min-h-11 items-center gap-1.5 rounded-full border border-primary-tint-line bg-primary-tint px-3.5 text-[0.9375rem] font-semibold text-ink"
            >
              {show === "knows" ? t("tabKnows") : t("tabLearn")}
              <X className="h-4 w-4 text-ink-soft" strokeWidth={2.2} aria-hidden />
            </button>
          )}
          {shown.length === 0 ? (
            <p data-testid="daily-empty" className="mt-5 text-base text-ink">
              {show === "knows" ? t("knowsEmpty") : t("allTicked")}
            </p>
          ) : (
            <Lines items={shown} done={done} busy={busy} onToggle={onToggle} open={open} onOpen={onOpen} />
          )}
          {/* CDC's own sentence, whole and in sight while a line is unticked
              (docs/specs/DIA_A_DIA.md): it is what the list is for. */}
          {pending > 0 && show !== "knows" && day.reached.note && (
            <p data-testid="daily-note" className="mt-4 text-[0.9375rem] leading-relaxed text-ink">
              {day.reached.note}
            </p>
          )}
        </section>
      )}

      {/* Something the child does that is not on the list is a note, written
          where every note is: one button, the tab's own word. It was a
          sentence and an 18 px link (usability run, 2026-12-26). Its row is
          the 44 px of the button, so the target moves nothing around it. */}
      {(day.reached || day.coming) && (
        <div className="mt-5 flex min-h-11">
          <Link
            href="/dashboard"
            data-testid="daily-tell-more"
            className="ad-btn ad-btn-ghost min-h-11 px-4 text-[0.9375rem]"
          >
            <PencilLine className="h-4 w-4" strokeWidth={2} aria-hidden />
            {t("tellMoreCta")}
          </Link>
        </div>
      )}

      {day.coming && (
        <details data-testid="daily-coming" open={!day.reached} className={`group/stage mt-6 border-y border-line ${day.reached ? "" : "lg:mt-0"}`}>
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

      {/* In sight, not folded: some of CDC's advice is a warning («no lo
          zarandees nunca»), and a warning is never behind a tap. */}
      {day.tip && (
        <section aria-labelledby="daily-tip-title" data-testid="daily-tip" data-idea={day.tip.id} className="mt-8">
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
