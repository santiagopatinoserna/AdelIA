"use client";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { streamAgent, getSuggestions, dismissSuggestion } from "@/lib/agent-client-browser";
import type { AgentCard, AgentThread } from "@/lib/agent-types";
import type { Citation, EvidenceCitation } from "@/lib/chat-types";
import { AnswerContent } from "@/components/answer-content";
import { ArrowUpRight, Mic, Phone, RotateCcw } from "lucide-react";
import { CardRenderer, type CardActionHandler } from "./cards/card-renderer";
import { AgentInput } from "./agent-input";
import { AgentSources } from "./agent-sources";
import { PanelMore } from "./panel-more";
import { track } from "@/lib/analytics";
import { ProfileSwitcher } from "./profile-switcher";
import { GrowthMark, monthsSince, useGrowthMarkLabel } from "./growth-mark";
import { askExampleKey } from "@/lib/ask-example";
import { todayInAppZone } from "@/lib/dates";
import { useActiveProfile } from "@/lib/profile-context";
import { Link, useRouter } from "@/lib/navigation";
import { takeLandingQuestion } from "@/lib/landing-question";
import { urgentCallNumber } from "@/lib/emergency";

// An assistant turn now carries what it cited (audit 3.7). Empty arrays on a
// user turn and on any answer that cited nothing, which is most of them.
type Msg = {
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  evidence_citations: EvidenceCitation[];
  // A turn that failed carries what to send again: "Volver a preguntar"
  // replaces the failed exchange with the same question, sent once.
  retry?: DriveInput;
  // A turn that asked with a clarify card shows no text, but the questions
  // go into the history: her next message, typed or pressed, answers them,
  // and the API never asks the same topic twice (2026-11-09).
  asked?: string;
};

type DriveInput = {
  message?: string; display?: string;
  card_action?: { intent: string; tool_name: string; tool_args: object };
  clarification?: { field: string; value: string };
  clarifications?: { field: string; value: string }[];
};

// The failed turn's placeholder becomes the sentence; only a turn she typed
// (or a clarify press, which re-sends her question) can be asked again. A
// confirmation is not replayed: if the write landed before the stream broke,
// a second one would note the same entry twice.
function failTurn(p: Msg[], content: string, input: DriveInput): Msg[] {
  const n = [...p];
  const last = n[n.length - 1];
  if (input.message && last?.role === "assistant") {
    n[n.length - 1] = { ...last, content, retry: input };
  } else {
    n.push({ role: "assistant", content, citations: [], evidence_citations: [] });
  }
  return n;
}

// Must track routers/agent.py (HISTORY_MAX_MESSAGES / HISTORY_MAX_CHARS_PER_MESSAGE).
// The transcript was sent whole, growing by two entries per turn, so it used
// to cross the API's cap on the 13th exchange and every later request failed.
// The router trims now instead of refusing, but sending 12 turns rather than
// the whole session also stops paying for bandwidth nobody reads: the model
// never sees more than this either way.
const HISTORY_MAX_MESSAGES = 12;
const HISTORY_MAX_CHARS_PER_MESSAGE = 2000;

// Telegram-first daily diary: the bot lives outside the app on purpose.
const TELEGRAM_BOT_URL = `https://t.me/${process.env.NEXT_PUBLIC_TELEGRAM_BOT ?? "Adelia_godiai_bot"}`;

// "Hay demasiadas cosas, no sé dónde leer" (a mother, 2026-11-09). The first
// screen is the conversation: the greeting, her baby's age, "Hoy" when there
// is something today, the record button and the field. The example questions
// are on "Preguntar" (the `mode` prop below).
// Everything else (the API's suggestion cards, the visit summary, the
// questionnaire, imports, "Guardar mi cuenta") is under one folded "Más"
// (panel-more.tsx), once each. Once she asks, the thread is alone: no
// greeting, no "Más", no suggestion card under the answer, only the cards of
// the turn itself (a record to confirm, a question with buttons). There is no
// desktop rail any more: it drew the same suggestions a second time.
//
// `today` is the one line of "Hoy" (components/today-follows-child): the
// page fetches it and swaps it when she picks another child; the canvas only
// decides where it sits, under the greeting, and only while the thread is
// empty.
//
// `initialThread` is the stored conversation she was in (GET /agent/thread),
// read on the server. The panel still opens on her baby and "Hoy", as every
// account's always has; "Seguir la conversación" brings the thread back in one
// tap. `askKey` names the question she typed on the landing
// (lib/landing-question): it is sent once, on mount.
//
// `mode` is which of the menu's two screens this is (docs/specs/
// ADELIA_SIMPLE.md, "Quitar antes de añadir"). The field, the thread and the
// API turn are the same in both: a note typed on "Preguntar" is still noted
// and a question typed on "Guardar" is still answered, since the graph decides
// that, not the screen. What changes is what the first screen invites:
//   * "save" (/dashboard): the record button, "Hoy", "Más", and a field that
//     shows how a note is written;
//   * "ask" (/dashboard/preguntar): three questions she can send in one tap,
//     two of them about what she noted, and a field that says "ask". No "Hoy",
//     no "Más" and no record button: nothing here that is not a question.
// Each is its own route, so a tab tap opens that screen clean; the
// conversation she was in is stored and "Seguir la conversación" brings it
// back on either.
export function AgentCanvas({
  locale,
  mode = "save",
  today = null,
  initialThread = null,
  askKey = null,
  isGuest = false,
}: {
  locale: string;
  mode?: "save" | "ask";
  today?: React.ReactNode;
  initialThread?: AgentThread | null;
  askKey?: string | null;
  isGuest?: boolean;
}) {
  const t = useTranslations("agent");
  const tg = useTranslations("guestSpace");
  const tAsk = useTranslations("showcaseAsk");
  const tDemo = useTranslations("demo");
  const router = useRouter();
  const { activeId, profiles } = useActiveProfile();
  // Her baby's name in the greeting when we have it: the same server-fed
  // profile list the ProfileProvider starts with, so the first render already
  // has it and nothing is set after mount (7adb21c). Only a child's name: the
  // parent's own row ("Mi perfil", relationship self) is not a baby.
  const active = profiles.find((p) => p.id === activeId);
  const activeName = active?.relationship === "child" ? active.display_name?.trim() : undefined;
  const growthMark = useGrowthMarkLabel();
  // One example question that fits the child on screen (lib/ask-example: Lucía
  // at 5 months was once offered a question about a 13-month-old). Read from
  // the server-fed profile list during render, so nothing is set after mount
  // (7adb21c). Noon in Madrid, as the age line counts.
  const months =
    active?.relationship === "child" && active.date_of_birth
      ? monthsSince(active.date_of_birth, new Date(`${todayInAppZone()}T12:00:00`))
      : null;
  // Her own record first: the two questions the code answers from her notes
  // with the trend (agent/diary; tests/test_route_rules.py holds these very
  // sentences to the rule in the three languages). Then one for the sources.
  const askExamples = [
    { id: "ask-example-fed", text: tAsk("fed") },
    { id: "ask-example-weight", text: tAsk("weight") },
    { id: "ask-example", text: tAsk(askExampleKey(months)) },
  ];
  const askMode = mode === "ask";
  // Only a thread about the child on screen can be resumed; one about a
  // sibling stays in the history.
  const resumable =
    initialThread && initialThread.messages.length > 0 &&
    (!initialThread.profile_id || initialThread.profile_id === activeId)
      ? initialThread
      : null;
  const [messages, setMessages] = useState<Msg[]>([]);
  // The stored conversation the next turn continues (services/agent_thread).
  const threadRef = useRef<string | null>(null);
  // The child that conversation is about: the one of its first turn. A turn
  // about another child opens its own (Santiago, 2026-12-15), so the screen
  // starts clean with it instead of mixing the two under one name.
  const threadChild = useRef<string | null>(null);
  const [resumed, setResumed] = useState(false);
  function resume() {
    if (!resumable) return;
    threadRef.current = resumable.id;
    threadChild.current = resumable.profile_id ?? activeId;
    setResumed(true);
    setMessages(resumable.messages.map((m) => ({
      role: m.role, content: m.content,
      citations: m.citations ?? [], evidence_citations: m.evidence_citations ?? [],
    })));
  }
  const [cards, setCards] = useState<AgentCard[]>([]);
  const [busy, setBusy] = useState(false);
  // What the API says the turn is doing while she waits (status frames):
  // set only from the stream, never on mount (the duplicated-DOM bug, 7adb21c).
  const [waitStage, setWaitStage] = useState<{ stage: string; sources: number } | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const epochRef = useRef(0);
  // Cards a turn delivered (a clarify question, a record to confirm) must
  // survive a refresh of the dashboard suggestions. The refresh used to
  // REPLACE the list, so a suggestions request that finished after the turn
  // wiped the card she had to answer.
  const turnCardIds = useRef(new Set<string>());
  const withSuggestions = (suggested: AgentCard[]) => (prev: AgentCard[]) => {
    const kept = prev.filter((c) => turnCardIds.current.has(c.id));
    return [...kept, ...suggested.filter((c) => !turnCardIds.current.has(c.id))];
  };

  // A chart belongs to the answer it came with. It used to stay at the foot
  // of the thread for the rest of the visit: last week's feeds under the
  // answer about a fever, under the empty panel after "Nueva conversación",
  // and under her other child's name after a switch. The next turn and a new
  // conversation take it away; the child it was drawn for is kept with it, so
  // it is never shown under another one (the filter is in the render below,
  // not an effect: nothing to set when she switches). A question with buttons
  // is the same: «¿Cuánto ha marcado el termómetro?» is about the child she
  // asked for, and pressing it under the other one answered for her.
  const cardChild = useRef(new Map<string, string | null>());
  function dropCards(types: string[]) {
    const gone = new Set(
      cards.filter((c) => types.includes(c.type) && turnCardIds.current.has(c.id)).map((c) => c.id));
    if (gone.size === 0) return;
    gone.forEach((id) => { turnCardIds.current.delete(id); cardChild.current.delete(id); });
    setCards((p) => p.filter((c) => !gone.has(c.id)));
  }
  const dropTrends = () => dropCards(["trend"]);

  useEffect(() => {
    let alive = true;
    getSuggestions(activeId, locale).then((c) => { if (alive) setCards(withSuggestions(c)); }).catch(() => {});
    return () => { alive = false; };
  }, [activeId, locale]);

  // The landing's question, answered here and only once: taking it out of
  // sessionStorage is what makes a second mount (React's dev double effect, a
  // reload) find nothing to send. The ?ask key leaves the address bar too.
  useEffect(() => {
    if (!askKey) return;
    const question = takeLandingQuestion(askKey);
    router.replace("/dashboard");
    if (question) void drive({ message: question });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askKey]);

  // `display` is what her bubble shows when it differs from what the API
  // gets: a clarify press sends her question again with the value, and the
  // transcript shows the button she pressed.
  async function drive(input: DriveInput) {
    const { display, ...body } = input;
    const epoch = ++epochRef.current;
    const stale = () => epochRef.current !== epoch;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setWaitStage(null);
    // Her words under another child: a conversation of its own. A confirmed
    // card is not one, it stays with the child it names.
    const another = Boolean(body.message) && messages.length > 0 && threadChild.current !== activeId;
    if (another) {
      threadRef.current = null;
      setMessages([]);
      dropCards(["trend", "clarify"]);
    } else {
      dropTrends();
    }
    if (another || messages.length === 0) threadChild.current = activeId;
    const cardsChild =
      (body.card_action?.tool_args as { profile_id?: string } | undefined)?.profile_id;
    // A failed exchange is not history: neither the error sentence nor the
    // question it failed on (that one is being sent again, or was abandoned).
    const history = body.message && !another
      ? messages
          .filter((m, k) =>
            !(m.role === "assistant" && ((m.content === "" && !m.asked) || m.retry)) &&
            !(m.role === "user" && messages[k + 1]?.retry))
          .slice(-HISTORY_MAX_MESSAGES)
          .map((m) => ({
            role: m.role,
            content: (m.content || m.asked || "").slice(0, HISTORY_MAX_CHARS_PER_MESSAGE),
          }))
      : undefined;
    // She wrote instead of pressing: her words answer the card, which goes.
    if (body.message && display === undefined && !body.clarification && !body.clarifications) {
      const pending = cards.filter((c) => c.type === "clarify" && turnCardIds.current.has(c.id));
      if (pending.length > 0) {
        pending.forEach((c) => turnCardIds.current.delete(c.id));
        setCards((p) => p.filter((c) => !pending.some((q) => q.id === c.id)));
      }
    }
    // Funnel steps (no-op without consent): that she asked, never what. A
    // clarify press answers the question already counted.
    const asking = Boolean(body.message) && display === undefined;
    if (asking) track(messages.some((m) => m.role === "user") ? "follow_up" : "question_sent");
    if (body.message)
      setMessages((p) => [
        ...p,
        { role: "user", content: display ?? body.message!, citations: [], evidence_citations: [] },
        { role: "assistant", content: "", citations: [], evidence_citations: [] },
      ]);
    try {
      for await (const ev of streamAgent(
        {
          ...body, profile_id: activeId, locale, thread_id: threadRef.current,
          ...(history ? { history } : {}),
        },
        controller.signal,
      )) {
        if (stale()) break;
        if (ev.type === "thread") {
          // A card of the other child, confirmed here, is stored in a
          // conversation of hers: this one goes on where it was.
          if (!cardsChild || cardsChild === threadChild.current) threadRef.current = ev.thread_id;
        } else if (ev.type === "status") {
          setWaitStage({ stage: ev.stage, sources: ev.sources });
        } else if (ev.type === "token") {
          setMessages((p) => { const n = [...p]; const last = n[n.length - 1];
            if (last?.role === "assistant") n[n.length - 1] = { ...last, content: last.content + ev.content }; return n; });
        } else if (ev.type === "card") {
          turnCardIds.current.add(ev.card.id);
          if (ev.card.type === "trend" || ev.card.type === "clarify")
            cardChild.current.set(ev.card.id, activeId);
          setCards((p) => [ev.card, ...p.filter((c) => c.id !== ev.card.id)]);
          if (ev.card.type === "clarify") {
            const pl = ev.card.payload as { question: string; questions?: { question: string }[] };
            const asked = (pl.questions?.map((q) => q.question) ?? [pl.question]).join("\n");
            setMessages((p) => { const n = [...p]; const last = n[n.length - 1];
              if (last?.role === "assistant") n[n.length - 1] = { ...last, asked }; return n; });
          }
        } else if (ev.type === "final") {
          if (asking) track("answer_shown");
          setMessages((p) => { const n = [...p]; const last = n[n.length - 1];
            if (last?.role === "assistant")
              n[n.length - 1] = { ...last, citations: ev.citations, evidence_citations: ev.evidence_citations };
            return n; });
        } else if (ev.type === "error") {
          // The API answered and said it could not: not her connection. Mostly
          // the model being unreachable (no key, an outage, a rate limit); the
          // red flags already ran before it, without any model.
          setMessages((p) => failTurn(p, t("unavailableAnswer"), input));
        }
      }
    } catch (err) {
      // Only a real abort is silent. Swallowing everything is what turned the
      // API's 422 into an empty assistant bubble with no error, no toast and
      // no way to tell the session had died; same shape chat-page-client.tsx
      // already uses.
      const aborted =
        controller.signal.aborted ||
        (err instanceof DOMException && err.name === "AbortError");
      if (!stale() && !aborted) {
        setMessages((p) => {
          const last = p[p.length - 1];
          return last?.role === "assistant" && !last.content ? failTurn(p, t("errorAnswer"), input) : p;
        });
      }
    } finally { if (!stale()) setBusy(false); }
  }

  function retry(i: number) {
    const failed = messages[i];
    if (busy || !failed?.retry) return;
    setMessages((p) => p.slice(0, i - 1));
    void drive(failed.retry);
  }

  const onCardAction: CardActionHandler = (intent, card, value, answers) => {
    turnCardIds.current.delete(card.id);
    if (intent === "cancel") { setCards((p) => p.filter((c) => c.id !== card.id)); return; }
    if (intent === "confirm") {
      const pl = card.payload as { tool_name: string; tool_args: object };
      setCards((p) => p.filter((c) => c.id !== card.id));
      void drive({ card_action: { intent: "confirm", tool_name: pl.tool_name, tool_args: pl.tool_args } });
      getSuggestions(activeId, locale).then((c) => setCards(withSuggestions(c))).catch(() => {});
      return;
    }
    if (intent === "clarify") {
      type Opt = { value: string; label: string };
      const pl = card.payload as {
        field: string; message: string; options: Opt[]; skip: Opt;
        questions?: { field: string; options: Opt[]; skip: Opt }[];
      };
      setCards((p) => p.filter((c) => c.id !== card.id));
      if (answers && answers.length > 0) {
        // Her bubble shows the buttons she pressed; the API gets the values.
        const labels = answers.map((a) => {
          const q = pl.questions?.find((x) => x.field === a.field);
          return [...(q?.options ?? []), ...(q ? [q.skip] : [])].find((o) => o.value === a.value)?.label ?? a.value;
        });
        void drive({ message: pl.message, display: labels.join(" · "), clarifications: answers });
        return;
      }
      const chosen = [...pl.options, pl.skip].find((o) => o.value === value);
      void drive({
        message: pl.message, display: chosen?.label ?? value,
        clarification: { field: pl.field, value: value ?? pl.skip.value },
      });
      return;
    }
    if (intent === "answer") {
      const pl = card.payload as { field: string };
      setCards((p) => p.filter((c) => c.id !== card.id));
      void drive({ card_action: { intent: "confirm", tool_name: "completar_perfil", tool_args: { field: pl.field, value } } });
      getSuggestions(activeId, locale).then((c) => setCards(withSuggestions(c))).catch(() => {});
      return;
    }
    // navigation intents from action cards — no dead LLM messages
    if (intent === "open_briefing" || intent === "share_briefing") {
      const pl = card.payload as { briefing_id?: string };
      router.push(`/dashboard/briefings/${pl.briefing_id ?? ""}`);
      return;
    }
    if (intent === "process_docs") { router.push("/dashboard/overview"); return; }
    if (intent === "daily_diary") { window.open(TELEGRAM_BOT_URL, "_blank", "noopener"); return; }
    if (intent === "link_telegram") { router.push("/dashboard/ingestion/telegram"); return; }
    if (intent === "regen_briefing") { router.push("/dashboard/briefings"); return; }
    // unknown intent: no-op (avoid sending dead "[intent]" messages to the LLM)
  };

  // She closed a suggestion: gone now, and the server remembers it for her
  // account (services/dismissals), so neither a reload nor another phone
  // brings it back. A failed save costs nothing worse than seeing it again.
  function dismiss(card: AgentCard) {
    const key = card.payload.dismiss_key;
    setCards((p) => p.filter((c) => c.id !== card.id));
    if (typeof key === "string") void dismissSuggestion(key).catch(() => {});
  }

  // The cards of the turn (a record to confirm, a question with buttons) sit
  // in the thread; the API's standing suggestions only under "Más".
  const turnCards = cards.filter(
    (c) =>
      turnCardIds.current.has(c.id) &&
      (!cardChild.current.has(c.id) || cardChild.current.get(c.id) === activeId),
  );
  const suggestions = cards.filter((c) => !turnCardIds.current.has(c.id));

  return (
    <div
      data-testid="agent-canvas"
      className="ad-agent-canvas flex h-[calc(100dvh-7rem)] flex-col md:h-[calc(100dvh-3.5rem)]"
    >
      {/* One reading column, the page's main landmark. On a desktop with no
          conversation yet, the column is one group in the middle of the
          screen: the greeting, "Hoy", "Más" and, right under them, the field
          (December redesign, problem 1: the greeting floated in the middle,
          «Grabar la consulta» alone in the corner and the field 800 px
          below). Once she asks, the thread takes the height and the field
          goes to the foot, as on a phone. A phone and a tablet read from the
          top with the field under the thumb (usability run, 2026-11-11). */}
      <main
        className={`mx-auto flex min-h-0 w-full max-w-2xl flex-1 flex-col ${
          messages.length === 0 ? "lg:justify-center lg:pb-[6vh]" : ""
        }`}
      >
        <ProfileSwitcher />
        {/* "Falta el botón para grabar la cita con el médico" (2026-11-06):
            the real recorder, consent first, one tap from the main screen,
            for every account, and visible while a conversation is open too.
            "Guardar mi cuenta" moved under "Más" (2026-11-09): two links
            side by side above the greeting was where "no sé dónde leer"
            started. */}
        {/* A <header>, not a <div>: the thread below stays the first div of
            this column, the scroll area whose bottom is the fold
            (e2e/showcase.spec.ts measures it as `main > div`). */}
        {/* Once a conversation is open the record button says «Grabar» (the
            short name for it, guestSpace.recordConsultShort; its accessible
            name stays the full one): with the full label «Nueva conversación»
            wrapped to a second row at 360 px, and at 390 in French, and took
            52 px from the answer (usability run, 2026-11-11). */}
        {/* Two quiet actions, no outlines (problem 3): they are doors, and the
            field is the action. The record button keeps its pine words and
            its micro, so it still reads as something to press. */}
        <header className="flex flex-wrap items-center gap-1 px-2 pt-2 sm:px-3">
          {!askMode && (
            <Link
              href="/dashboard/consulta/grabar"
              data-testid="record-consult"
              aria-label={messages.length > 0 ? tg("recordConsult") : undefined}
              className="ad-btn ad-btn-quiet px-3 text-[0.9375rem] text-primary-text hover:text-primary-text-hover"
            >
              <Mic className="h-[1.125rem] w-[1.125rem]" strokeWidth={2.2} aria-hidden />
              {messages.length > 0 ? tg("recordConsultShort") : tg("recordConsult")}
            </Link>
          )}
          {messages.length === 0 && resumable && !resumed && !askKey && (
            <button
              type="button"
              data-testid="continue-conversation"
              onClick={resume}
              className="ad-btn ad-btn-quiet px-3 text-[0.9375rem] text-primary-text hover:text-primary-text-hover"
            >
              {tg("continueConversation")}
            </button>
          )}
          {/* A conversation hides the greeting and "Hoy": this is the way
              back to them. The conversation stays in the history. */}
          {messages.length > 0 && (
            <button
              type="button"
              data-testid="new-conversation"
              disabled={busy}
              onClick={() => { threadRef.current = null; setMessages([]); dropTrends(); }}
              className="ad-btn ad-btn-quiet px-3 text-[0.9375rem] text-ink"
            >
              {tg("newConversation")}
            </button>
          )}
        </header>
        {/* Empty state on lg+: this area takes only its content's height
            (`flex: 0 1 auto`), so main centres it together with the header
            above and the field below, instead of centring the greeting alone
            and leaving the field at the foot. It still shrinks and scrolls
            when a short viewport cannot hold it, so nothing is pushed out of
            reach. From lg only: on a tablet held upright (768x1024) centring
            opened the panel on about 250 px of blank above the greeting
            (usability run, 2026-11-11). The tablet and the phone read from
            the top. */}
        <div
          className={`min-h-0 overflow-y-auto px-5 pb-3 pt-3 sm:px-6 md:px-3 ${
            messages.length === 0 ? "flex-1 lg:flex-[0_1_auto] lg:pb-6" : "flex-1"
          }`}
        >
          {/* The one headline of this screen, the only serif on it. */}
          {/* Always the page's h1; once the thread has started it stays for
              screen readers only (axe page-has-heading-one), and the answers
              below start their headings at h2. */}
          <h1 className={messages.length === 0 ? "ad-rise text-balance font-display text-page text-ink" : "sr-only"}>
            {askMode
              ? activeName ? t("askGreetingWithName", { name: activeName }) : t("askGreeting")
              : activeName ? t("greetingWithName", { name: activeName }) : t("greeting")}
          </h1>
          {/* Her baby's real name and age, one quiet line. Nothing when the
              profile has no date of birth. */}
          {messages.length === 0 && growthMark && <GrowthMark label={growthMark} />}
          {messages.length === 0 && !askMode && today}
          {/* Questions to start with, each sent in one tap, so "Preguntar" is
              not an empty field. One example used to sit on the home, between
              "Hoy" and "Más", where she had come to note something; here they
              are what the screen is for. Three, not a showcase: two that her
              own notes answer and one for the sources. */}
          {messages.length === 0 && askMode && (
            <div className="mt-7">
              {/* Rows, as the landing's suggestions: one tap sends, the arrow
                  says so. They were underlined italic quotes, read as
                  citations rather than as something to press (problem 6).
                  No «Por ejemplo» over them (2026-12-26): the title already
                  asks, and a row with an arrow is plainly something to send
                  (UX_PRINCIPLES 2). */}
              <ul data-testid="ask-examples" className="flex flex-col">
                {askExamples.map((q) => (
                  <li key={q.id} className="border-t border-line first:border-t-0">
                    <button
                      type="button"
                      data-testid={q.id}
                      disabled={busy}
                      onClick={() => void drive({ message: q.text })}
                      className="flex min-h-[52px] w-full items-center gap-3 rounded-lg py-3 text-left text-base leading-snug text-ink hover:bg-surface-2 disabled:cursor-wait disabled:text-ink-soft"
                    >
                      <span className="min-w-0 flex-1">{q.text}</span>
                      <ArrowUpRight className="h-[1.125rem] w-[1.125rem] shrink-0 text-primary-text" aria-hidden />
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {messages.length === 0 && !askMode && (
            <PanelMore cards={suggestions} isGuest={isGuest} onAction={onCardAction} onDismiss={dismiss} />
          )}
          {messages.map((m, i) => {
            // A turn that answered with a card only (a record to confirm, a
            // question with buttons) leaves no text: no empty bubble for it.
            const last = i === messages.length - 1;
            if (m.role === "assistant" && !m.content && !(busy && last)) return null;
            if (m.role === "user") {
              return (
                <div key={i} data-testid="agent-message" data-role="user" className="my-3 flex justify-end">
                  <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-primary-tint px-4 py-2.5 text-base text-ink">
                    {m.content}
                  </p>
                </div>
              );
            }
            // The answer is read like the demo's: Markdown, the plan's
            // sections and map, quiet citation markers, at full width. It used
            // to be printed raw, "## Hoy - **...**" (AUDITORIA_UX.md, 11c).
            //
            // The guard's referral opens with the call, one tap, as on the
            // demo (UX_PRINCIPLES 13): the panel said «Llama al 112» only as
            // text (usability run, 2026-11-11). The number comes from the
            // API's fixed frame, which already picks the country's number;
            // the referral follows whole, untouched.
            const call = m.retry ? null : urgentCallNumber(m.content, m.evidence_citations);
            return (
              <div key={i} data-testid="agent-message" data-role="assistant" className="my-4 [&_[data-testid=answer-content]]:mt-0">
                {call && (
                  <a
                    data-testid="call-emergency"
                    href={`tel:${call}`}
                    className="ad-btn ad-btn-danger ad-btn-lg mb-4 w-full"
                  >
                    <Phone className="h-5 w-5" aria-hidden />
                    {tDemo("callEmergency", { number: call })}
                  </a>
                )}
                {m.retry ? (
                  <>
                    <p role="alert" className="text-base text-ink">{m.content}</p>
                    {last && (
                      <button
                        type="button"
                        onClick={() => retry(i)}
                        disabled={busy}
                        className="ad-btn ad-btn-ghost mt-3 min-h-[44px] px-4 text-sm disabled:opacity-60"
                      >
                        <RotateCcw className="h-4 w-4" strokeWidth={2} aria-hidden />
                        {t("retry")}
                      </button>
                    )}
                  </>
                ) : m.content ? (
                  <AnswerContent level={2} recordLinks={m.citations.length > 0}>{m.content}</AnswerContent>
                ) : (
                  <p role="status" data-testid="agent-wait" className="flex items-center gap-2.5 text-base text-ink-soft">
                    <span className="ad-pulse-dot shrink-0" aria-hidden />
                    {waitStage?.stage === "writing"
                      ? t("statusWriting", { count: waitStage.sources })
                      : waitStage?.stage === "searching"
                        ? t("statusSearching")
                        : t("thinking")}
                  </p>
                )}
                {/* The sources behind the markers in the text above, the same
                    cards the chat renders (audit 3.7), folded into one line
                    that a marker tap opens (agent-sources.tsx). */}
                <AgentSources citations={m.citations} evidence={m.evidence_citations} locale={locale} />
              </div>
            );
          })}
          {/* The cards of the turn, in the thread at every width. No
              standing suggestion here: a Telegram card under an answer or
              under "¿Lo anoto así?" competed with what she came to read. */}
          {turnCards.length > 0 && (
            <div className="mt-3 flex flex-col gap-3">
              {turnCards.map((c) => <CardRenderer key={c.id} card={c} onAction={onCardAction} />)}
            </div>
          )}
        </div>
        {/* After an answer the field says it continues the same topic: the
            history of this conversation rides with the next question. */}
        <AgentInput disabled={busy} onStop={() => abortRef.current?.abort()}
                    placeholder={
                      messages.length > 0 ? tg("followUpPlaceholder")
                        : askMode ? t("askPlaceholder") : undefined
                    }
                    onSubmit={(text) => void drive({ message: text })} />
      </main>
    </div>
  );
}
