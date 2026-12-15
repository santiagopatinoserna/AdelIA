"""The /dashboard agent runs the agent graph (AGENT_GRAPH steps 4-5).

`run_turn` replaces the old model-and-tools loop (`run_agent_turn`, retired).
The loop survives as the graph's `track` node, bounded to 3 steps, for her
own data and for whatever the router cannot place. A plan or a fact question
takes the same contract path as the chat; a diary line becomes a card and is
written only when she confirms it; a fever without a reading gets the
question with buttons.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from adelia.agent import record as rec
from adelia.agent.orchestrator import MAX_STEPS, run_turn
from adelia.db import AsyncSessionLocal
from adelia.enrichment.profile_service import ProfileFacts
from adelia.models import Observation, Profile
from adelia.services.answer_contract import chat_system_prompt

from tests.db_helpers import make_user
from tests.pg_gate import PG_AVAILABLE
from tests.test_chat_orchestrator import _evidence_match

pg_only = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")
MADRID = ZoneInfo("Europe/Madrid")


def _exploding_provider():
    class P:
        async def stream_step(self, *, system, messages, tools):
            raise AssertionError("this path must not reach the tool loop")
            yield  # pragma: no cover
    return P()


async def _collect(gen):
    return [e async for e in gen]


def test_the_tool_loop_is_bounded_to_three_steps():
    assert MAX_STEPS == 3


async def test_a_fact_question_takes_the_contract_path_not_the_tool_loop():
    seen: dict = {}

    async def fake_stream(system_prompt, user_message, history=None, **kwargs):
        seen["system"] = system_prompt
        yield "Hacia los 8 meses [ev_1]."

    facts = ProfileFacts(None, "Lucía", None, "F", 6)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts), \
         patch("adelia.services.chat_orchestrator.detect_temporal_intent", return_value=None), \
         patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks", return_value=[]), \
         patch("adelia.services.chat_orchestrator.embed_texts", return_value=[[0.1] * 1024]), \
         patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query",
               return_value=[_evidence_match()]), \
         patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None,
                                         message="¿A qué edad empiezan a gatear?"))
    assert seen["system"] == chat_system_prompt("es", shape="question")
    # The two stages of the wait come first (2026-11-11), then the answer.
    assert [e.type for e in events] == ["status", "status", "token", "final"]
    assert events[-1].evidence_citations[0]["tag"] == "ev_1"


async def test_a_fever_without_a_reading_gets_the_clarify_card():
    facts = ProfileFacts(None, "Lucía", None, "F", 6)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None,
                                         message="Tiene fiebre, ¿qué hago?"))
    cards = [e.card for e in events if e.type == "card"]
    assert [c["type"] for c in cards] == ["clarify"]
    assert cards[0]["payload"]["message"] == "Tiene fiebre, ¿qué hago?"
    assert events[-1].type == "final"


@pg_only
async def test_a_diary_line_becomes_a_card_and_writes_nothing():
    user_id = await make_user()
    facts = ProfileFacts(None, "Lucía", None, "F", 6)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts):
        events = await _collect(run_turn(user_id=user_id, profile_id=None,
                                         message="hoy ha tenido 37,8 a las 5 de la tarde"))
    (card,) = [e.card for e in events if e.type == "card"]
    assert card["type"] == "confirm" and card["payload"]["tool_name"] == rec.RECORD_TOOL
    async with AsyncSessionLocal() as session:
        n = await session.scalar(sa.select(sa.func.count()).select_from(Observation)
                                 .where(Observation.user_id == user_id))
    assert n == 0


@pg_only
async def test_confirming_the_card_writes_one_row_for_that_child_and_compares():
    user_id = await make_user()
    async with AsyncSessionLocal() as session:
        child = Profile(user_id=user_id, display_name="Lucía", relationship="child",
                        is_default=True)
        session.add(child)
        await session.commit()
        await session.refresh(child)
    facts = ProfileFacts(child.id, "Lucía", None, "F", 6)
    # A fixed afternoon, not the wall clock: run at 00:03, "five minutes ago"
    # is yesterday and the reply rightly says "ayer", which failed this test
    # every night in the first minutes after midnight.
    now = datetime(2026, 10, 27, 16, 10, tzinfo=MADRID)
    yesterday = rec.RecordDraft("temperature", 37.2, "°C", now - timedelta(days=1), "37,2")
    today = rec.RecordDraft("temperature", 37.8, "°C", now - timedelta(minutes=5), "37,8")

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)

    async def _confirm(draft):
        action = {"intent": "confirm", "tool_name": rec.RECORD_TOOL,
                  "tool_args": rec.draft_args(draft)}
        with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
             patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts), \
             patch("adelia.agent.graph.datetime", _Frozen):
            return await _collect(run_turn(user_id=user_id, profile_id=child.id, message="",
                                           card_action=action))

    await _confirm(yesterday)
    events = await _confirm(today)
    text = "".join(e.content for e in events if e.type == "token")
    assert text.startswith("Anotado: 37,8 °C, hoy a las 16:05")
    assert text.endswith("La anterior: ayer, 37,2 °C.")
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            sa.select(Observation).where(Observation.user_id == user_id)
            .order_by(Observation.observed_at)
        )).scalars().all()
    assert [(r.value, r.profile_id, r.source) for r in rows] == [
        (37.2, child.id, "agent"), (37.8, child.id, "agent"),
    ]


# --- whose card it is (review of the #83-#86 stack, 2026-12-14) -----------------


async def _two_children(user_id):
    async with AsyncSessionLocal() as session:
        nora = Profile(user_id=user_id, display_name="Nora", relationship="child",
                       is_default=True)
        adel = Profile(user_id=user_id, display_name="Adel", relationship="child")
        session.add_all([nora, adel])
        await session.commit()
        await session.refresh(nora)
        await session.refresh(adel)
    return nora, adel


async def _noted(user_id):
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            sa.select(Observation).where(Observation.user_id == user_id)
        )).scalars().all()
    return [(r.kind, r.value, r.profile_id) for r in rows]


@pg_only
async def test_a_card_confirmed_after_she_switched_child_is_saved_for_the_child_it_asked_about():
    """Nora is active, she notes a feed and the card appears. She taps Adel's chip
    (the thread stays on screen) and then «Sí». The browser sends Adel as the
    active child: the feed used to be written on Adel's record, counted in his
    «Tomas, hoy» and drawn on his chart. The card now names its child and the
    confirmation is that child's turn."""
    user_id = await make_user()
    nora, adel = await _two_children(user_id)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider):
        events = await _collect(run_turn(user_id=user_id, profile_id=nora.id,
                                         message="ha tomado 120 ml a las 4"))
        (card,) = [e.card for e in events if e.type == "card"]
        assert card["payload"]["tool_args"]["profile_id"] == str(nora.id)
        action = {"intent": "confirm", "tool_name": card["payload"]["tool_name"],
                  "tool_args": card["payload"]["tool_args"]}
        confirmed = await _collect(run_turn(user_id=user_id, profile_id=adel.id, message="",
                                            card_action=action))
    assert "".join(e.content for e in confirmed if e.type == "token").startswith("Anotado")
    assert await _noted(user_id) == [("feed", 120.0, nora.id)]


@pg_only
async def test_a_card_of_the_tool_loop_names_its_child_too():
    """`completar_perfil` and `generar_briefing` pause on the same kind of card: a
    date of birth offered for Nora must not be saved on Adel because she switched."""
    user_id = await make_user()
    nora, adel = await _two_children(user_id)

    class _AsksToSave:
        async def stream_step(self, *, system, messages, tools):
            yield {"type": "tool_call", "id": "t1", "name": "completar_perfil",
                   "args": {"field": "date_of_birth", "value": "2026-07-10"}}

    # A question about her own data goes to the tool loop, where the model may
    # offer to save the fact it is missing.
    with patch("adelia.agent.orchestrator.get_provider", lambda: _AsksToSave()):
        events = await _collect(run_turn(user_id=user_id, profile_id=nora.id,
                                         message="¿en qué percentil está?"))
        (card,) = [e.card for e in events if e.type == "card" and e.card["type"] == "confirm"]
        assert card["payload"]["tool_args"]["profile_id"] == str(nora.id)
        action = {"intent": "confirm", "tool_name": "completar_perfil",
                  "tool_args": card["payload"]["tool_args"]}
        await _collect(run_turn(user_id=user_id, profile_id=adel.id, message="",
                                card_action=action))
    async with AsyncSessionLocal() as session:
        born = dict((await session.execute(
            sa.select(Profile.display_name, Profile.date_of_birth)
            .where(Profile.user_id == user_id))).all())
    assert born == {"Nora": date(2026, 7, 10), "Adel": None}


@pytest.mark.parametrize("message", [
    "¿cuántas veces ha vomitado hoy? le duele la cabeza",
    "¿cuántas veces se ha golpeado la cabeza esta semana?",
])
async def test_a_hurt_head_reaches_the_tool_loop_and_not_the_circumference(message):
    """Both were answered «Perímetro craneal: nada anotado…» by code, without the
    model or a source (review of 2026-12-15). The loop can read her symptoms."""
    asked: list[str] = []

    class _Reads:
        async def stream_step(self, *, system, messages, tools):
            asked.append(messages[-1]["content"])
            yield {"type": "text", "delta": "Lo miro en lo anotado."}

    facts = ProfileFacts(None, "Nora", None, "F", 8)
    with patch("adelia.agent.orchestrator.get_provider", lambda: _Reads()), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None, message=message))
    assert asked, "the tool loop was not reached"
    assert "erímetro" not in "".join(e.content or "" for e in events if e.type == "token")


@pg_only
async def test_a_note_is_never_written_under_a_profile_that_is_not_hers():
    """`run_turn` carries on with the id the browser sent when the profile does not
    resolve, and the foreign key is to profiles.id alone: the row was accepted
    under another account's child. The writer checks, whatever the door."""
    user_id, other = await make_user(), await make_user()
    theirs, _ = await _two_children(other)
    draft = rec.RecordDraft("feed", 120.0, "ml", datetime.now(MADRID) - timedelta(minutes=5),
                            "120 ml")
    for sent, in_card in ((theirs.id, None), (None, theirs.id)):
        args = rec.draft_args(draft)
        if in_card is not None:
            args["profile_id"] = str(in_card)
        action = {"intent": "confirm", "tool_name": rec.RECORD_TOOL, "tool_args": args}
        with patch("adelia.agent.orchestrator.get_provider", _exploding_provider):
            events = await _collect(run_turn(user_id=user_id, profile_id=sent, message="",
                                             card_action=action))
        assert [e.type for e in events] == ["error"], (sent, in_card)
    assert await _noted(user_id) == []
    assert await _noted(other) == []


@pg_only
async def test_with_no_child_sent_the_tools_read_the_default_child_never_the_account():
    """The browser sends no profile id (a first load, an old tab). The age was the
    default child's and the tools got None, which every reader takes as the whole
    account: the vaccines tool then counted a brother's doses as hers."""
    from adelia.agent.executor import ToolOutcome

    user_id = await make_user()
    nora, _ = await _two_children(user_id)
    seen: dict = {}

    async def _tool(name, args, *, user_id, profile_id, locale, facts):
        seen.update(name=name, profile_id=profile_id, facts=facts.profile_id)
        return ToolOutcome(text="ok")

    class _AsksVaccines:
        def __init__(self):
            self.calls = 0

        async def stream_step(self, *, system, messages, tools):
            self.calls += 1
            if self.calls == 1:
                yield {"type": "tool_call", "id": "t1", "name": "proximas_vacunas", "args": {}}
            else:
                yield {"type": "token", "text": "Listo."}

    provider = _AsksVaccines()
    with patch("adelia.agent.orchestrator.get_provider", lambda: provider), \
         patch("adelia.agent.orchestrator.execute_tool", _tool):
        await _collect(run_turn(user_id=user_id, profile_id=None,
                                message="¿qué vacunas le tocan?"))
    assert seen == {"name": "proximas_vacunas", "profile_id": nora.id, "facts": nora.id}


# --- the thread, through the real wiring (2026-11-09) ----------------------------


async def _agent_turn(message, history, seen):
    async def fake_stream(system_prompt, user_message, history=None, **kwargs):
        seen["history"] = history
        seen["user"] = user_message
        yield "Respuesta [ev_1]."

    async def fake_embed(texts):
        seen.setdefault("embedded", []).append(list(texts))
        return [[0.1] * 1024 for _ in texts]

    facts = ProfileFacts(None, "Lucía", None, "F", 14)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts), \
         patch("adelia.services.chat_orchestrator.detect_temporal_intent", return_value=None), \
         patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks", return_value=[]), \
         patch("adelia.services.chat_orchestrator.embed_texts", fake_embed), \
         patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query",
               return_value=[_evidence_match()]), \
         patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
        return await _collect(run_turn(user_id=uuid4(), profile_id=None, message=message,
                                       history=history))


async def test_a_follow_up_embeds_her_words_in_the_topic_never_the_last_answer():
    seen: dict = {}
    naps = "¿Cuántas siestas tiene que hacer un bebé de 8 meses?"
    history = [{"role": "user", "content": naps},
               {"role": "assistant", "content": "Suelen hacer 2 siestas [ev_1]."}]
    await _agent_turn("¿y por la noche?", history, seen)
    assert seen["embedded"][0][0] == f"{naps}\n¿y por la noche?"
    assert seen["history"] == history


async def test_a_new_topic_after_noting_a_fever_reaches_the_model_without_it():
    seen: dict = {}
    history = [{"role": "user", "content": "Tiene 38.7. Seguimos su temp"},
               {"role": "assistant", "content": "Anotado: 38,7 °C, hoy a las 10:57."}]
    await _agent_turn("¿Cuándo puede empezar a comer huevo?", history, seen)
    assert seen["embedded"][0][0] == "¿Cuándo puede empezar a comer huevo?"
    assert seen["history"] == []
    assert "38" not in seen["user"]


@pg_only
async def test_a_check_up_line_is_one_card_and_three_notes_of_the_same_child():
    """«Peso 7,2 kg, talla 68 cm, PC 43 cm»: one card, one «Sí», three rows, each
    of its kind, all of the child the card was for and at the same moment
    (docs/specs/ADELIA_SIMPLE.md, point 2). No model anywhere."""
    user_id = await make_user()
    nora, adel = await _two_children(user_id)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider):
        events = await _collect(run_turn(
            user_id=user_id, profile_id=nora.id,
            message="En la revisión: peso 7,2 kg, talla 68 cm, PC 43 cm"))
        (card,) = [e.card for e in events if e.type == "card"]
        assert card["payload"]["body"].startswith(
            "Peso: 7,2 kg · Talla: 68 cm · Perímetro craneal: 43 cm, hoy")
        assert await _noted(user_id) == []  # nothing before she confirms
        action = {"intent": "confirm", "tool_name": card["payload"]["tool_name"],
                  "tool_args": card["payload"]["tool_args"]}
        confirmed = await _collect(run_turn(user_id=user_id, profile_id=adel.id, message="",
                                            card_action=action))
    reply = "".join(e.content for e in confirmed if e.type == "token")
    assert reply.startswith("Anotado: peso 7,2 kg, talla 68 cm, perímetro craneal 43 cm, hoy")
    assert sorted(await _noted(user_id)) == sorted([
        ("weight", 7.2, nora.id), ("length", 68.0, nora.id), ("head", 43.0, nora.id)])
    async with AsyncSessionLocal() as session:
        moments = (await session.execute(
            sa.select(Observation.observed_at, Observation.unit, Observation.source)
            .where(Observation.user_id == user_id))).all()
    assert len({m.observed_at for m in moments}) == 1
    assert sorted(m.unit for m in moments) == ["cm", "cm", "kg"]
    assert {m.source for m in moments} == {"agent"}


@pytest.mark.parametrize("line,body", [
    ("perímetro craneal 38,5", "Perímetro craneal: 38,5 cm"),
    ("pesa 4,5 kg, mide 55 cm y PC 38,5",
     "Peso: 4,5 kg · Talla: 55 cm · Perímetro craneal: 38,5 cm"),
    ("peso 4,6 kg, talla 55,5 cm, perímetro cefálico 38,2 cm",
     "Peso: 4,6 kg · Talla: 55,5 cm · Perímetro craneal: 38,2 cm"),
    ("head circumference 38.5", "Perímetro craneal: 38,5 cm"),
    ("périmètre crânien 38,5", "Perímetro craneal: 38,5 cm"),
    ("périmètre céphalique 38,5", "Perímetro craneal: 38,5 cm"),
    ("tour de tête 38,5", "Perímetro craneal: 38,5 cm"),
    ("elle pèse 4,5 kg et 38,5 de périmètre crânien",
     "Peso: 4,5 kg · Perímetro craneal: 38,5 cm"),
])
async def test_the_head_of_a_one_month_old_is_a_note_and_not_a_referral(line, body):
    """The red flags run before the note, and read 38,5 cm of head as 38,5 °C:
    under 3 months every check-up line got the emergency reply and no card
    (review of 2026-12-15)."""
    facts = ProfileFacts(None, "Nora", None, "F", 1)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None, message=line))
    (card,) = [e.card for e in events if e.type == "card"]
    assert card["payload"]["body"].startswith(body)
    assert "112" not in "".join(e.content or "" for e in events if e.type == "token")


@pg_only
async def test_a_tampered_check_up_card_writes_nothing_at_all():
    user_id = await make_user()
    nora, _ = await _two_children(user_id)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider):
        events = await _collect(run_turn(
            user_id=user_id, profile_id=nora.id, message="pesa 7,2 kg y mide 68 cm"))
        (card,) = [e.card for e in events if e.type == "card"]
        args = {**card["payload"]["tool_args"],
                "also": [{"kind": "length", "value": 680, "unit": "cm"}]}
        refused = await _collect(run_turn(
            user_id=user_id, profile_id=nora.id, message="",
            card_action={"intent": "confirm", "tool_name": card["payload"]["tool_name"],
                         "tool_args": args}))
    assert "No he podido anotarlo" in "".join(e.content for e in refused if e.type == "token")
    assert await _noted(user_id) == []


@pg_only
async def test_the_weeks_she_was_born_at_are_saved_through_the_profile_card():
    """«Nació en la semana 32», said later: the profile tool keeps it, and a
    number no pregnancy has is refused in words, never stored."""
    from adelia.agent.orchestrator import _run_write_tool
    from adelia.enrichment import profile_service

    user_id = await make_user()
    nora, adel = await _two_children(user_id)
    saved = await _run_write_tool("completar_perfil",
                                  {"field": "gestational_weeks", "value": "32"},
                                  user_id=user_id, profile_id=nora.id, locale="es")
    assert saved.text == "Dato guardado en el perfil."
    for bad in ("9", "52", "treinta y dos"):
        refused = await _run_write_tool("completar_perfil",
                                        {"field": "gestational_weeks", "value": bad},
                                        user_id=user_id, profile_id=adel.id, locale="es")
        assert "de 22 a 44" in refused.text
    async with AsyncSessionLocal() as session:
        hers = await profile_service.get_profile_facts(session, user_id=user_id,
                                                       profile_id=nora.id)
        his = await profile_service.get_profile_facts(session, user_id=user_id,
                                                      profile_id=adel.id)
    assert hers.gestational_weeks == 32 and his.gestational_weeks is None


@pg_only
@pytest.mark.parametrize("locale, says", [
    ("es", "ya haya pasado"), ("en", "already come"), ("fr", "déjà passé")])
async def test_a_birthday_still_to_come_is_refused_in_words(locale, says):
    """The card of `completar_perfil` took any date the model wrote, 2062 for 2026
    included, and her age went with it. Not a date at all used to be an error in
    the middle of the turn."""
    from adelia.agent.orchestrator import _run_write_tool
    from adelia.enrichment import profile_service

    user_id = await make_user()
    nora, _ = await _two_children(user_id)
    async with AsyncSessionLocal() as session:
        was = (await profile_service.get_profile(
            session, profile_id=nora.id, user_id=user_id)).date_of_birth
    for bad in ("2062-03-27", "27 de marzo", ""):
        refused = await _run_write_tool("completar_perfil",
                                        {"field": "date_of_birth", "value": bad},
                                        user_id=user_id, profile_id=nora.id, locale=locale)
        assert says in refused.text
    async with AsyncSessionLocal() as session:
        kept = await profile_service.get_profile(session, profile_id=nora.id, user_id=user_id)
    assert kept.date_of_birth == was
