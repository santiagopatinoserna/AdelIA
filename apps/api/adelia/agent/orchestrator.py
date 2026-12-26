from __future__ import annotations
import logging
import time
from datetime import datetime
from typing import AsyncIterator, Callable
from uuid import UUID, uuid4

from adelia.agent.events import AgentEvent
from adelia.agent import cards, development_signs, diary
from adelia.agent.graph import (
    ACCOUNT_CLARIFY_FIELDS,
    LOCAL_TZ,
    GraphDeps,
    Retrieved,
    WriteOutcome,
    stream_graph,
)
from adelia.agent.route import log_route
from adelia.agent.tools import TOOLS, is_write_tool
from adelia.agent.executor import execute_tool
from adelia.agent.provider import get_provider
from adelia.enrichment.profile_service import load_profile_facts
from adelia.services.answer_contract import agent_system_prompt
from adelia.services.citations import prune_and_renumber
from adelia.services.scope import Scope

logger = logging.getLogger(__name__)

MAX_STEPS = 3

# Bounds for a history that arrives from a browser. routers/agent.py trims to
# these same numbers at the door and rejects only a `system` role; this is the
# second line of defence, because run_turn is also called directly
# (tests, future surfaces) and because a `system` turn smuggled into the
# transcript would override the guardrails below. Now genuinely the pair
# routers/chat.py:30-31 uses, which the comment always claimed.
HISTORY_MAX_MESSAGES = 12
HISTORY_MAX_CHARS_PER_MESSAGE = 2000
ALLOWED_HISTORY_ROLES = ("user", "assistant")


def sanitize_history(history: list[dict] | None) -> list[dict]:
    """Keep only user/assistant turns, capped in count and length.

    The system prompt is NEVER taken from the caller: _system_prompt(locale)
    rebuilds it on every turn from services/answer_contract.
    """
    clean: list[dict] = []
    for item in history or []:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        if role not in ALLOWED_HISTORY_ROLES:
            continue  # 'system' and anything else: dropped, not trusted
        content = item.get("content")
        if isinstance(content, str):
            content = content[:HISTORY_MAX_CHARS_PER_MESSAGE]
        elif not isinstance(content, list):
            continue  # tool_result/tool_use blocks are lists; scalars are not
        clean.append({"role": role, "content": content})
    return clean[-HISTORY_MAX_MESSAGES:]

# The agent's whole system prompt used to be the three persona sentences now
# kept in services/answer_contract._AGENT_PERSONA: no citation obligation, no
# disclaimer, no "say you don't know". /dashboard renders this agent, not the
# chat, so the parent's first question was answered with none of the clinical
# safeguards the chat has carried since v0.1.1. Both surfaces now compose the
# same contract from the same module.


def _system_prompt(locale: str) -> str:
    return agent_system_prompt(locale)


def card_child(card_action: dict | None) -> UUID | None:
    """The child a confirmation card was asked about, as the card carries it."""
    if not card_action or card_action.get("intent") != "confirm":
        return None
    raw = (card_action.get("tool_args") or {}).get("profile_id")
    try:
        return UUID(str(raw)) if raw else None
    except ValueError:
        return None


def turn_child(profile_id: UUID | None, card_action: dict | None) -> UUID | None:
    """Whose turn this is: the card's child when she is confirming a card, else
    the child the browser says is active.

    A card used to be saved for whichever child was active at the tap. She
    notes a feed with Nora active, the card appears, she taps her other child's
    chip (the thread stays on screen) and confirms: the feed was written on the
    brother's record, counted in his "Tomas, hoy" and drawn on his chart, and
    nothing on screen named either child. The same held for a date of birth the
    agent offered to save (`completar_perfil`), which gates every age rule, and
    for a briefing. Review of the #83-#86 stack, 2026-12-14.
    """
    return card_child(card_action) or profile_id


def _for_child(card: dict, profile_id: UUID | None) -> dict:
    """A confirmation card names its child, so the write cannot change hands.
    The id comes back from the browser with the rest of the args and is checked
    like any other profile id (routers/agent.post_turn, `_DbRecordStore.save`)."""
    if card.get("type") != "confirm" or profile_id is None:
        return card
    payload = card.get("payload") or {}
    args = {**(payload.get("tool_args") or {}), "profile_id": str(profile_id)}
    return {**card, "payload": {**payload, "tool_args": args}}


async def run_turn(*, user_id: UUID, profile_id: UUID | None, message: str,
                   history: list[dict] | None = None, card_action: dict | None = None,
                   locale: str = "es",
                   clarification: dict | None = None,
                   clarifications: list[dict] | None = None,
                   on_final: Callable[[dict], None] | None = None,
                   ) -> AsyncIterator[AgentEvent]:
    """One /dashboard turn through the agent graph (AGENT_GRAPH steps 4-5).

    Replaces `run_agent_turn`, the model-and-tools loop that answered every
    turn here. The graph decides first: a red flag is the referral (no model,
    no key needed), a plan or a fact question takes the chat's contract path
    over her record and the evidence, a diary line becomes a confirmation
    card, a fever without a reading gets one question with buttons, and her
    own data, or anything the router cannot place, goes to the tool loop
    below (`_track`), now bounded to MAX_STEPS. A confirmed card goes
    straight to its write.

    `on_final` receives the graph's final state (kind, intent, the turn's
    place in the conversation), which the SSE frames do not carry. Only
    scripts/conversation_battery.py passes it, so a battery turn is this very
    path; the frames are the same with or without it.
    """
    from adelia.services import chat_orchestrator

    started = time.perf_counter()
    stamps: dict[str, float] = {}

    def _mark(stage: str) -> None:
        stamps.setdefault(stage, round(time.perf_counter() - started, 3))

    messages = sanitize_history(history)
    # A confirmed card is about the child it was asked about (turn_child).
    profile_id = turn_child(profile_id, card_action)
    # Who the turn is about, once. Every clinical tool needs the age and the
    # sex, and none of them should open a session to ask (audit 3.5, 3.9).
    facts = await load_profile_facts(user_id=user_id, profile_id=profile_id)
    _mark("facts")
    pid = facts.profile_id or profile_id
    scope = Scope(user_id=user_id, profile_id=pid)
    text_history = [m for m in messages if isinstance(m.get("content"), str)]

    async def _route(text: str, **kwargs):
        return await log_route("agent", text, **kwargs)

    async def _retrieve(state) -> Retrieved:
        known = state.get("facts") or facts
        # The graph's `thread` node already read the conversation: the search
        # is her words in this topic (agent/conversation), never AdelIA's last
        # answer glued in front, which is how a "niño enfermo" frame kept
        # coming back on 2026-11-09.
        resolved = state.get("conversation") is not None
        # A milestone or a behaviour topic also searches its warning signs
        # (agent/development_signs.py, behind settings.development_signs_retrieval).
        return await chat_orchestrator.retrieve_for_account(
            scope, question=state["message"],
            search_text=state.get("search_query") if resolved else None,
            history=None if resolved else text_history, locale=locale,
            age_months=known.age_months, baby_name=known.display_name,
            development=development_signs.applies(state),
        )

    def _stream(system_prompt: str, user_message: str, history: list[dict] | None = None,
                effort: str | None = None):
        # `history` is this topic's part of the transcript when the graph
        # hands it (nothing of an earlier topic, nothing she corrected);
        # `effort`, the thinking effort it chose for this answer (None: default).
        return chat_orchestrator._guarded_stream(
            system_prompt, user_message, history=text_history if history is None else history,
            effort=effort,
        )

    # The tools and the writes get the child the turn resolved (`pid`), not the
    # id the browser sent: with none sent, the vaccines tool read the whole
    # account's vaccination cards while the age was the default child's, so a
    # brother's doses could cover hers ("no le falta ninguna").
    async def _write_tool(name: str, args: dict) -> WriteOutcome:
        outcome = await _run_write_tool(name, args, user_id=user_id, profile_id=pid,
                                        locale=locale)
        return WriteOutcome(text=outcome.text, card=outcome.card)

    def _track_for(state):
        # The tool loop sees this topic too: a new topic starts clean.
        c = state.get("conversation")
        return _track(state, messages=c.model_history if c is not None else messages,
                      user_id=user_id, profile_id=pid, locale=locale, facts=facts,
                      now=deps.now())

    deps = GraphDeps(
        route=_route, retrieve=_retrieve, stream=_stream,
        can_ask=True, can_write=True, record_store=_DbRecordStore(user_id, pid),
        write_tool=_write_tool, track=_track_for,
        clarify_fields=ACCOUNT_CLARIFY_FIELDS, clarify_round=2,
    )
    state = {
        "surface": "agent", "locale": locale, "message": message or "", "account": True,
        "facts": facts, "history": messages, "card_action": card_action,
        "clarification": clarification, "clarifications": clarifications,
    }
    final: dict = {}
    try:
        async for event in stream_graph(state, deps):
            kind = event["type"]
            if kind == "token":
                _mark("first")
                yield AgentEvent(type="token", content=event["content"])
            elif kind == "card":
                _mark("first")
                yield AgentEvent(type="card", card=_for_child(event["card"], pid))
            elif kind == "tool_call":
                yield AgentEvent(type="tool_call", tool_name=event["tool_name"])
            elif kind == "status":
                _mark(event["stage"])
                yield AgentEvent(type="status", content=event["stage"],
                                 sources=int(event.get("sources") or 0))
            elif kind == "final":
                final = event["state"]
                if on_final is not None:
                    on_final(final)
                yield AgentEvent(
                    type="final",
                    citations=[_as_dict(c) for c in final.get("citations") or []],
                    evidence_citations=list(final.get("evidence_citations") or []),
                )
    except Exception as exc:  # noqa: BLE001
        _mark("error")
        yield AgentEvent(type="error", content=str(exc))
    finally:
        _log_timing(final, stamps, round(time.perf_counter() - started, 3))


def _log_timing(final: dict, stamps: dict[str, float], total_s: float) -> None:
    """One line per turn: where its time went, never a word of what she wrote.

    The 21 s from «Preguntar» to the first word of 2026-12-26 could only be pieced
    together from the conversation battery (`stages_s`): a real visitor's turn left
    no trace of its stages. Seconds from the start of the turn: the profile read,
    the search began (`searching`), the answering model was called (`writing`),
    the first token or card reached her (`first`).
    """
    logger.info(
        "agent turn kind=%s intent=%s via=%s shape=%s effort=%s route_s=%s reason=%s "
        "sources=%d facts_s=%s searching_s=%s writing_s=%s first_s=%s error_s=%s total_s=%s",
        final.get("kind"), final.get("intent"), final.get("intent_via"), final.get("shape"),
        final.get("effort"), final.get("route_s"), final.get("route_reason"),
        len({getattr(m, "source_id", None) or id(m) for m in final.get("evidence") or []}),
        stamps.get("facts"), stamps.get("searching"),
        stamps.get("writing"), stamps.get("first"), stamps.get("error"), total_s,
    )


def _as_dict(citation) -> dict:
    return citation.model_dump(mode="json") if hasattr(citation, "model_dump") else citation


async def _track(state, *, messages: list[dict], user_id: UUID, profile_id: UUID | None,
                 locale: str, facts, now: datetime | None = None) -> AsyncIterator[dict]:
    """The graph's `track` node for the agent: the model with the tools, MAX_STEPS at most.

    Her own data (percentiles, vaccines due, her reports and lab results),
    briefings and profile fixes, and whatever the router could not place.
    The provider is resolved LATE, here and not when the turn starts: a
    missing or broken LLM key used to kill the whole stream, red-flag
    referral included (2026-08-31), and the guard has already run by now.
    Write tools are never run here: they become a confirmation card and the
    turn pauses until she confirms (principle 3).

    A question about what she noted that the rules can read («¿cuántas tomas
    lleva hoy?», «¿cómo va su peso?») is answered from her notes in code, with
    no model at all (agent/diary, 2026-11-21): the numbers are her own, a model
    could only miscount them, and the answer does not wait on a provider.
    """
    ask = diary.parse_question(state["message"])
    if ask is not None:
        readings = await diary.read_notes(
            Scope(user_id=user_id, profile_id=facts.profile_id or profile_id), ask,
            now=now or datetime.now(LOCAL_TZ), locale=locale, facts=facts,
        )
        text = diary.reply(readings)
        yield {"type": "token", "content": text}
        for reading in readings:
            if reading.card is not None:
                yield {"type": "card", "card": reading.card}
        yield {"type": "result", "answer": text, "citations": [], "evidence_citations": []}
        return
    provider = get_provider()
    convo = list(messages) + [{"role": "user", "content": state["message"]}]
    # Citations accumulated across every tool call of the turn, so the final
    # SSE frame carries one contiguous numbering (services/citations).
    turn_citations: list[dict] = []
    turn_evidence: list[dict] = []
    answer: list[str] = []

    def _result() -> dict:
        return {"type": "result", "answer": "".join(answer), "citations": turn_citations,
                "evidence_citations": turn_evidence}

    for _ in range(MAX_STEPS):
        assistant_text = ""
        tool_calls: list[dict] = []
        async for ev in provider.stream_step(system=_system_prompt(locale), messages=convo,
                                             tools=TOOLS):
            if ev["type"] == "token":
                assistant_text += ev["text"]
                yield {"type": "token", "content": ev["text"]}
            elif ev["type"] == "tool_call":
                tool_calls.append(ev)
        answer.append(assistant_text)
        if not tool_calls:
            yield _result()
            return
        # record the assistant turn (text + tool_use) for the next model call
        convo.append({"role": "assistant", "content": _assistant_blocks(assistant_text, tool_calls)})
        tool_results = []
        for tc in tool_calls:
            yield {"type": "tool_call", "tool_name": tc["name"]}
            if is_write_tool(tc["name"]):
                confirm = cards.card_confirm(uuid4().hex[:12], _confirm_title(tc["name"], locale),
                                             tc["name"], tc["args"])
                yield {"type": "card", "card": confirm}
                yield _result()  # pause: wait for the user's confirm action
                return
            outcome = await execute_tool(tc["name"], tc["args"], user_id=user_id,
                                         profile_id=profile_id, locale=locale, facts=facts)
            if outcome.card:
                yield {"type": "card", "card": outcome.card}
            # Drop the citations the tool's answer never referenced and
            # continue the turn's numbering, so the markers the model
            # copies into its reply point at the cards the parent sees.
            text, kept_citations, kept_evidence = prune_and_renumber(
                outcome.text, outcome.citations, outcome.evidence_citations,
                citation_offset=len(turn_citations),
                evidence_offset=len(turn_evidence),
            )
            turn_citations.extend(kept_citations)
            turn_evidence.extend(kept_evidence)
            tool_results.append({"type": "tool_result", "tool_use_id": tc["id"], "content": text})
        convo.append({"role": "user", "content": tool_results})
    yield _result()


class ProfileNotHers(Exception):
    """A write was aimed at a profile that is not a live profile of this account."""


class _DbRecordStore:
    """Observations for one child of one account (agent/record, migration 0023)."""

    def __init__(self, user_id: UUID, profile_id: UUID | None):
        self.user_id, self.profile_id = user_id, profile_id

    async def save(self, draft) -> None:
        from adelia.db import AsyncSessionLocal
        from adelia.agent.record import is_at_birth
        from adelia.enrichment.profile_service import get_profile
        from adelia.services.birth import note_at_birth
        from adelia.services.observations import add_observation

        async with AsyncSessionLocal() as session:
            # The last door before the row. `run_turn` falls back to the id the
            # browser sent when the profile did not resolve, and the foreign key
            # is to profiles.id alone: without this check a note could be filed
            # under another account's child, or under one she had deleted in
            # another tab, where no Historial would ever show it again.
            if self.profile_id is not None:
                child = await get_profile(
                    session, profile_id=self.profile_id, user_id=self.user_id)
                if child is None:
                    raise ProfileNotHers(self.profile_id)
                if is_at_birth(draft, child.date_of_birth) and await note_at_birth(
                        session, user_id=self.user_id, profile_id=self.profile_id,
                        born=child.date_of_birth, draft=draft):
                    await session.commit()
                    return
            await add_observation(
                session, user_id=self.user_id, profile_id=self.profile_id, kind=draft.kind,
                value=draft.value, unit=draft.unit, text=draft.text,
                observed_at=draft.observed_at, source="agent", timed=draft.timed,
            )
            await session.commit()

    async def on_birth_day(self, born):
        from adelia.agent.record import as_draft
        from adelia.db import AsyncSessionLocal
        from adelia.services.birth import noted_on_birth_day

        if self.profile_id is None:
            return []
        async with AsyncSessionLocal() as session:
            return [as_draft(row) for row in await noted_on_birth_day(
                session, user_id=self.user_id, profile_id=self.profile_id, born=born)]

    async def previous(self, kind: str, before):
        from adelia.agent.record import as_draft
        from adelia.db import AsyncSessionLocal
        from adelia.services.observations import previous_comparable

        async with AsyncSessionLocal() as session:
            row = await previous_comparable(
                session, scope=Scope(user_id=self.user_id, profile_id=self.profile_id),
                kind=kind, before=before,
            )
            return as_draft(row) if row is not None else None


def _assistant_blocks(text: str, tool_calls: list[dict]) -> list[dict]:
    blocks: list[dict] = []
    if text:
        blocks.append({"type": "text", "text": text})
    for tc in tool_calls:
        blocks.append({"type": "tool_use", "id": tc["id"], "name": tc["name"], "input": tc["args"]})
    return blocks

def _confirm_title(name: str, locale: str) -> str:
    titles = {"generar_briefing": {"es": "¿Genero el briefing para el especialista?",
                                   "en": "Generate the briefing for the specialist?",
                                   "fr": "Générer le briefing pour le spécialiste ?"},
              "completar_perfil": {"es": "¿Guardo este dato en el perfil?",
                                   "en": "Save this to the profile?",
                                   "fr": "Enregistrer dans le profil ?"}}
    return titles.get(name, {}).get(locale, titles.get(name, {}).get("es", "¿Confirmas?"))

_WEEKS_REFUSED = (
    "No he guardado ese dato: las semanas de gestación al nacer van de 22 a 44. "
    "Dímelo otra vez con el número de semanas."
)


#: A date of birth the record cannot use: still to come, or not a date. Kept, it
#: would take her age away, and with it the fever rule under 3 months (review of
#: 2026-12-15). Refused in words: the turn goes on and she can say it again.
_BIRTH_DATE_REFUSED = {
    "es": "No he guardado la fecha de nacimiento: tiene que ser un día que ya haya pasado. "
          "Dímela otra vez con el día, el mes y el año.",
    "en": "I have not saved the date of birth: it has to be a day that has already come. "
          "Tell me again with the day, the month and the year.",
    "fr": "Je n’ai pas enregistré la date de naissance\u00a0: ce doit être un jour déjà passé. "
          "Redis-la-moi avec le jour, le mois et l’année.",
}


#: The child of the card is not a live profile any more (deleted in another tab).
#: Saying "Dato guardado" for a row nobody wrote, or building the briefing from
#: the whole account because the child came back as None, are the two things this
#: line replaces (review of 2026-12-15).
_CHILD_GONE = {
    "es": "No he guardado nada: ese perfil ya no está en tu cuenta. Recarga la página y "
          "dímelo otra vez.",
    "en": "I have not saved anything: that profile is no longer in your account. Reload the "
          "page and tell me again.",
    "fr": "Je n’ai rien enregistré\u00a0: ce profil n’est plus dans ton compte. Recharge la "
          "page et dis-le-moi à nouveau.",
}


def _to_specialty(raw: str):
    from adelia.schemas import Specialty
    try:
        return Specialty(raw.strip().lower())
    except ValueError:
        return Specialty.DEFAULT

async def _run_write_tool(name: str, args: dict, *, user_id: UUID, profile_id: UUID | None,
                          locale: str):
    from adelia.agent.executor import ToolOutcome
    from adelia.enrichment import profile_service
    from adelia.db import AsyncSessionLocal
    if name == "generar_briefing":
        from adelia.services import briefing_orchestrator
        from adelia.services.briefing_repo import create_briefing
        specialty = _to_specialty(args["specialty"])
        async with AsyncSessionLocal() as session:
            # Same child the turn is about: the agent's briefing used to be
            # built from the whole account, so a mother of two got a briefing
            # for her newborn carrying her four-year-old's history (audit 4.1).
            pid = await profile_service.resolve_profile_id(
                session, user_id=user_id, profile_id=profile_id
            )
            if pid is None and profile_id is not None:
                return ToolOutcome(text=_CHILD_GONE.get(locale, _CHILD_GONE["es"]))
            briefing = await create_briefing(session, user_id=user_id,
                                             target_specialty=specialty, profile_id=pid)
            await session.commit()
            bid = briefing.id
        await briefing_orchestrator.run(briefing_id=bid, user_id=user_id,
                                        target_specialty=specialty, locale=locale,
                                        profile_id=pid)
        from adelia.agent import cards
        return ToolOutcome(text="Briefing generado.",
                           card=cards.card_briefing(bid.hex[:12], str(bid), specialty.value, "ready", ""))
    if name == "completar_perfil":
        from datetime import date as _date
        field = args.get("field")
        value = args.get("value")
        async with AsyncSessionLocal() as session:
            pid = await profile_service.resolve_profile_id(session, user_id=user_id, profile_id=profile_id)
            if pid is None and profile_id is not None:
                return ToolOutcome(text=_CHILD_GONE.get(locale, _CHILD_GONE["es"]))
            if pid is not None:
                kwargs: dict = {}
                if field == "date_of_birth":
                    try:
                        kwargs["date_of_birth"] = _date.fromisoformat(str(value).strip())
                    except ValueError:
                        return ToolOutcome(text=_BIRTH_DATE_REFUSED.get(
                            locale, _BIRTH_DATE_REFUSED["es"]))
                elif field == "sex":
                    kwargs["sex"] = value
                elif field == "display_name":
                    kwargs["display_name"] = value
                elif field == "gestational_weeks":
                    # «Nació en la semana 32»: what moves her growth to the
                    # corrected age (pediatrics.growth_age). A number the model
                    # made up or misread is refused in words, never stored.
                    try:
                        kwargs["gestational_weeks"] = int(str(value).strip())
                    except ValueError:
                        return ToolOutcome(text=_WEEKS_REFUSED)
                if kwargs:
                    try:
                        await profile_service.update_profile(
                            session, profile_id=pid, user_id=user_id, **kwargs)
                    except profile_service.BirthDateInFuture:
                        return ToolOutcome(text=_BIRTH_DATE_REFUSED.get(
                            locale, _BIRTH_DATE_REFUSED["es"]))
                    except ValueError:
                        return ToolOutcome(text=_WEEKS_REFUSED)
            await session.commit()
        return ToolOutcome(text="Dato guardado en el perfil.")
    return ToolOutcome(text="(nada que hacer)")
