"""Lucía arrives with a week of notes, and code reads them back (ADELIA_SIMPLE, item 5).

AdelIA answers first from what a mother saved, with the trend. Until
2026-12-15 the demo baby could not show it: she had one diary line, so the
landing's visitor who asked «¿Cuánto ha comido esta semana?» read "nada
anotado" in her guest space, and on the keyless fallback the question went to
a model with a record that held no feeds at all.

What these tests hold:

* the week is a constant (demo/fixture.demo_notes): six feeds a day for the
  seven days before today and one weight, in the three languages, none today;
* a guest gets it as her own rows, sees it in Historial, and her question is
  answered by agent/diary with the trend card and no model;
* the keyless /demo/ask gives the same words and the same card, through the
  same graph: a red flag still answers first, nothing is embedded or
  generated, and the daily ceiling is neither charged nor in the way;
* the notes never reach a model: the sums are the code's.

No model is called anywhere here (CI has no keys).
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from jose import jwt

from adelia.agent import diary
from adelia.agent.graph import LOCAL_TZ
from adelia.agent.route import RouteDecision, route_by_rules
from adelia.config import settings
from adelia.db import AsyncSessionLocal
from adelia.demo.fixture import (
    DEMO_LOCALES, REPORT_WEIGHT_KG, SEX, demo_notes, demo_patient_context, demo_profile,
)
from adelia.enrichment.profile_service import ProfileFacts
from adelia.models import FunnelCounter, Observation
from adelia.routers import demo as demo_router
from adelia.services import funnel
from adelia.services import guest as guest_service

from tests.pg_gate import PG_AVAILABLE

pg_only = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")

MESSAGES = Path(__file__).resolve().parents[2] / "web" / "messages"
TODAY = date(2026, 12, 15)
NOW = datetime.combine(TODAY, time(9, 0), tzinfo=LOCAL_TZ)
#: Millilitres a day, seven days ago first (the fixture's rows, added up here
#: by hand so a change to them is a change to this line too).
DAY_TOTALS = [850, 840, 860, 830, 800, 780, 760]

CATALOG = {loc: json.loads((MESSAGES / f"{loc}.json").read_text(encoding="utf-8"))
           for loc in DEMO_LOCALES}
#: The two questions about her notes the ask screen offers (messages
#: `showcaseAsk`). The first is also the landing's first suggestion.
FED = {loc: CATALOG[loc]["showcaseAsk"]["fed"] for loc in DEMO_LOCALES}
WEIGHT = {loc: CATALOG[loc]["showcaseAsk"]["weight"] for loc in DEMO_LOCALES}
#: Yesterday's line of the answer, as agent/diary writes it in each language
#: (French with its no-break space before the colon).
YESTERDAY = {"es": "- ayer: 6 tomas, 760 ml", "en": "- yesterday: 6 feeds, 760 ml",
             "fr": "- hier\u00a0: 6 repas, 760 ml"}


# --- The fixture -----------------------------------------------------------------


@pytest.mark.parametrize("locale", DEMO_LOCALES)
def test_lucia_has_a_week_of_feeds_and_one_weight(locale):
    notes = demo_notes(locale, today=TODAY)
    feeds = [n for n in notes if n["kind"] == "feed"]
    weights = [n for n in notes if n["kind"] == "weight"]

    assert len(notes) == 43 and len(feeds) == 42 and len(weights) == 1
    days = sorted({n["date"] for n in feeds})
    assert days == [(TODAY - timedelta(days=d)).isoformat() for d in range(7, 0, -1)]
    assert [sum(n["value"] for n in feeds if n["date"] == day) for day in days] == DAY_TOTALS
    assert all(sum(1 for n in feeds if n["date"] == day) == 6 for day in days)
    assert all(n["unit"] == "ml" for n in feeds)
    assert (weights[0]["value"], weights[0]["unit"]) == (6.8, "kg")
    assert weights[0]["date"] == (TODAY - timedelta(days=5)).isoformat()
    assert notes == sorted(notes, key=lambda n: (n["date"], n["time"])), "oldest first"


def test_the_notes_are_her_words_in_her_language():
    assert demo_notes("es", today=TODAY)[0]["text"] == "ha tomado 150 ml"
    assert demo_notes("en", today=TODAY)[0]["text"] == "she had 150 ml"
    assert demo_notes("fr", today=TODAY)[0]["text"] == "elle a pris 150 ml"
    by_locale = {loc: next(n["text"] for n in demo_notes(loc, today=TODAY)
                           if n["kind"] == "weight") for loc in DEMO_LOCALES}
    assert by_locale == {"es": "pesa 6,8 kg", "en": "she weighs 6.8 kg", "fr": "elle pèse 6,8 kg"}


def test_yesterdays_last_feed_is_before_the_diary_line_that_today_reads():
    """«Hoy con Lucía» shows the newest note with a value: the night of five
    hours, written at 21:30 (services/guest). A later feed would replace it."""
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    last = max(n["time"] for n in demo_notes("es", today=TODAY) if n["date"] == yesterday)
    assert last < "21:30"


@pytest.mark.parametrize("locale", DEMO_LOCALES)
def test_the_notes_are_never_handed_to_a_model(locale):
    """The record the prompt reads stays the four items it was: a model given
    42 feeds would add them up, and the sums are the code's."""
    context = demo_patient_context(locale, today=TODAY)
    for note in demo_notes(locale, today=TODAY):
        assert note["text"] not in context
    assert "ml" not in context


# --- The guest: her own rows, Historial, and the answer ----------------------------


@pytest.fixture
def _secret(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret", "test-secret")
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_guest")


def _bearer(user_id) -> dict[str, str]:
    token = jwt.encode(
        {"sub": str(user_id), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        "test-secret", algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


async def _new_guest(client, locale: str = "es") -> tuple[uuid.UUID, uuid.UUID]:
    with patch("adelia.services.guest.fill_seed_embeddings", return_value=0):
        resp = await client.post("/guest", json={"locale": locale})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return uuid.UUID(body["user_id"]), uuid.UUID(body["profile_id"])


def _sse(text: str) -> list[tuple[str, dict]]:
    frames = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        event = next((ln[7:] for ln in block.splitlines() if ln.startswith("event: ")), None)
        data = next((ln[6:] for ln in block.splitlines() if ln.startswith("data: ")), None)
        if event:
            frames.append((event, json.loads(data) if data else {}))
    return frames


async def _guest_turn(client, guest, lucia, message: str, locale: str) -> tuple[str, list[dict]]:
    """One turn of the panel with every model forbidden: the text and the cards."""
    with patch("adelia.agent.orchestrator.get_provider",
               side_effect=AssertionError("her notes are counted by code, not by a model")), \
         patch("adelia.agent.route.route_by_model",
               side_effect=AssertionError("the rules read this question")):
        resp = await client.post("/agent/turn", headers=_bearer(guest), json={
            "message": message, "profile_id": str(lucia), "locale": locale})
    assert resp.status_code == 200, resp.text
    frames = _sse(resp.text)
    text = "".join(d.get("content", "") for e, d in frames if e == "token")
    return text, [d["card"] for e, d in frames if e == "card"]


def _payloads(cards: list[dict]) -> list[dict]:
    """The cards without their ids, which are random per answer."""
    return [{k: v for k, v in card.items() if k != "id"} for card in cards]


@pg_only
async def test_a_guest_has_the_week_as_her_own_rows(client, _secret):
    guest, lucia = await _new_guest(client)
    async with AsyncSessionLocal() as session:
        rows = (await session.scalars(
            sa.select(Observation).where(Observation.user_id == guest))).all()

    feeds = [r for r in rows if r.kind == "feed"]
    assert len(rows) == 44, "42 feeds, one weight and the night of five hours"
    assert len(feeds) == 42 and {r.source for r in feeds} == {"agent"}
    assert all(r.profile_id == lucia for r in rows), "filed under Lucía, like any note"
    today = datetime.now(LOCAL_TZ).date()
    assert all(r.observed_at.astimezone(LOCAL_TZ).date() < today for r in rows)
    newest = max(rows, key=lambda r: r.observed_at)
    assert (newest.kind, newest.value, newest.unit) == ("sleep", 5, "h")


@pg_only
async def test_historial_lists_yesterdays_feeds_with_their_hours(client, _secret):
    guest, lucia = await _new_guest(client)
    resp = await client.get("/history", headers=_bearer(guest),
                            params={"profile_id": str(lucia), "locale": "es"})
    assert resp.status_code == 200, resp.text
    yesterday = (datetime.now(LOCAL_TZ).date() - timedelta(days=1)).isoformat()
    day = next(d for d in resp.json()["days"] if d["day"] == yesterday)

    feeds = [n for n in day["notes"] if n["kind"] == "feed"]
    assert sorted(n["time"] for n in feeds) == [
        "07:00", "10:00", "13:00", "16:00", "18:30", "20:30"]
    assert all("ml" in n["text"] for n in feeds)


@pg_only
@pytest.mark.parametrize("locale", DEMO_LOCALES)
async def test_a_guest_asks_the_landings_question_and_code_answers_with_the_trend(
    client, _secret, locale,
):
    guest, lucia = await _new_guest(client, locale)
    text, cards = await _guest_turn(client, guest, lucia, FED[locale], locale)

    assert YESTERDAY[locale] in text
    assert len(text.splitlines()) == 9, "a title, six days, a gap and the last feed"
    assert len(cards) == 1
    payload = cards[0]["payload"]
    assert (cards[0]["type"], payload["style"]) == ("trend", "bars")
    assert [p["value"] for p in payload["points"]] == DAY_TOTALS[1:]


@pg_only
async def test_a_guest_asks_how_her_weight_is_going(client, _secret):
    guest, lucia = await _new_guest(client)
    text, cards = await _guest_turn(client, guest, lucia, WEIGHT["es"], "es")

    assert "6,8 kg" in text and "6,4 kg (informe)" in text
    assert "+0,4 kg en 21 días (+19 g al día)" in text
    assert "Percentil OMS" in text
    assert [p["value"] for p in cards[0]["payload"]["points"]] == [6.4, 6.8]


# === Counted by code from the fixture, and the keyless fallback ====================
#
# From here on the tests read Lucía's week the way routers/demo does, with no
# account and no row (`_lucia_notes` and agent/diary.read_given).


def _facts(today: date) -> ProfileFacts:
    profile = demo_profile("es", today=today)
    return ProfileFacts(None, "Lucía", date.fromisoformat(profile["date_of_birth"]), SEX, 5)


def test_nothing_is_dated_today_so_the_answer_is_the_same_at_any_hour():
    """Today is hers to note. And a visitor at 08:00 must not read a last day
    of one feed, nor a test hold a number that changes at lunchtime."""
    notes = demo_notes("es", today=TODAY)
    assert max(n["date"] for n in notes) == (TODAY - timedelta(days=1)).isoformat()
    ask = diary.parse_question(FED["es"])
    early = diary.reply(diary.read_given(
        demo_router._lucia_notes("es", NOW.replace(hour=0, minute=5)), ask,
        now=NOW.replace(hour=0, minute=5), locale="es"))
    late = diary.reply(diary.read_given(
        demo_router._lucia_notes("es", NOW.replace(hour=23, minute=55)), ask,
        now=NOW.replace(hour=23, minute=55), locale="es"))
    assert early == late


@pytest.mark.parametrize("locale", DEMO_LOCALES)
def test_the_report_weight_is_one_number_in_three_places(locale):
    """The report's line (what she reads), the guest's entity and the keyless
    note must say the same 6,4 kg, or the two curves start apart."""
    report = next(i for i in demo_profile(locale)["items"] if i["kind"] == "report")
    said = str(REPORT_WEIGHT_KG).replace(".", "." if locale == "en" else ",")
    assert f"{said} kg" in report["lines"][0].replace(" ", " ")
    name, value, unit = guest_service._GROWTH_ENTITIES[locale][0]
    assert (value, unit) == (REPORT_WEIGHT_KG, "kg")
    from_report = [n for n in demo_router._lucia_notes(locale, NOW) if n.from_report]
    assert [(n.kind, n.value, n.unit, n.timed) for n in from_report] == [
        ("weight", REPORT_WEIGHT_KG, "kg", False)]


# --- The landing's first suggestion ---------------------------------------------


@pytest.mark.parametrize("locale", DEMO_LOCALES)
def test_the_first_suggestion_asks_her_notes_back_and_the_rules_read_it(locale):
    """One sentence in two places: the landing's first suggestion and the ask
    screen's first example (messages `showcaseAsk.fed`). The rules read it with
    no model, so the landing's first tap never waits on a provider."""
    profile = demo_profile(locale)

    assert len(profile["suggested"]) == 3
    assert profile["suggested"][0] == FED[locale]
    assert route_by_rules(FED[locale], has_account=True).intent == "track"
    assert diary.parse_question(FED[locale]) == diary.NotesAsk(("feed",), 7)


# --- Counted by code ---------------------------------------------------------------


def test_the_week_read_back_to_the_millilitre():
    ask = diary.parse_question(FED["es"])
    readings = diary.read_given(demo_router._lucia_notes("es", NOW), ask, now=NOW, locale="es",
                                facts=_facts(TODAY))

    assert diary.reply(readings) == (
        "**Tomas, últimos 7 días**\n"
        "- ayer: 6 tomas, 760 ml\n"
        "- 13/12: 6 tomas, 780 ml\n"
        "- 12/12: 6 tomas, 800 ml\n"
        "- 11/12: 6 tomas, 830 ml\n"
        "- 10/12: 6 tomas, 860 ml\n"
        "- 09/12: 6 tomas, 840 ml\n"
        "\n"
        "Lo último: ayer a las 20:30, 130 ml."
    )
    card = readings[0].card
    assert (card["type"], card["payload"]["style"], card["payload"]["unit"]) == (
        "trend", "bars", "ml")
    assert [p["value"] for p in card["payload"]["points"]] == DAY_TOTALS[1:]
    assert card["payload"]["points"][-1]["text"] == "6 tomas, 760 ml"


def test_her_weight_is_the_reports_and_the_one_she_noted():
    ask = diary.parse_question(WEIGHT["es"])
    readings = diary.read_given(demo_router._lucia_notes("es", NOW), ask, now=NOW, locale="es",
                                facts=_facts(TODAY))

    assert diary.reply(readings) == (
        "**Peso**\n"
        "- 10/12: 6,8 kg\n"
        "- 19/11: 6,4 kg (informe)\n"
        "\n"
        "Desde el 19/11: +0,4 kg en 21 días (+19 g al día).\n"
        "Percentil OMS: 37 el 19/11, 42 el 10/12."
    )
    card = readings[0].card
    assert card["payload"]["style"] == "line"
    assert [p["value"] for p in card["payload"]["points"]] == [6.4, 6.8]


def test_a_day_with_notes_of_her_own_sits_on_top_of_lucias_week():
    """What a visitor notes today is read with the week, not instead of it."""
    notes = demo_router._lucia_notes("es", NOW)
    notes.append(diary.Note("feed", 120.0, "ml", NOW.replace(hour=8), "ha tomado 120 ml"))
    text = diary.reply(diary.read_given(notes, diary.parse_question(FED["es"]), now=NOW,
                                        locale="es"))

    assert "- hoy: 1 toma, 120 ml\n- ayer: 6 tomas, 760 ml" in text


# --- The keyless fallback: the same answer, through the same graph -----------------


def _no_model():
    """Every step of /demo/ask that costs, forbidden."""
    refuse = AssertionError("a notes question must not reach a paid step")
    return (
        patch("adelia.routers.demo.embed_texts", side_effect=refuse),
        patch("adelia.routers.demo.generate_answer", side_effect=refuse),
        patch("adelia.routers.demo.corpus_query", side_effect=refuse),
        patch("adelia.agent.route.route_by_model", side_effect=refuse),
    )


async def _demo_ask(client, question: str, locale: str, **extra):
    a, b, c, d = _no_model()
    with a, b, c, d:
        return await client.post("/demo/ask", json={"question": question, "locale": locale,
                                                    **extra})


@pg_only
@pytest.mark.parametrize("locale", DEMO_LOCALES)
@pytest.mark.parametrize("which", ["fed", "weight"])
async def test_the_keyless_answer_is_the_guests_answer(client, _secret, locale, which):
    """A visitor whose guest space could not be opened reads what a guest reads:
    the same words and the same card, from the same code over the same week."""
    question = (FED if which == "fed" else WEIGHT)[locale]
    guest, lucia = await _new_guest(client, locale)
    text, cards = await _guest_turn(client, guest, lucia, question, locale)

    resp = await _demo_ask(client, question, locale)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["kind"], body["intent"]) == ("tracked", "track")
    assert body["answer"] == text
    assert _payloads(body["cards"]) == _payloads(cards)
    assert body["evidence_citations"] == []
    assert body["disclaimer"]


@pg_only
@pytest.mark.parametrize("message, code", [
    ("¿Cuánto ha comido hoy? Tiene los labios azules", "labios azules"),
    ("¿Cuántas tomas lleva hoy? No respira bien", "no respira"),
    ("¿Cuánto ha comido esta semana? Ha convulsionado", "convulsionado"),
])
async def test_a_red_flag_inside_a_notes_question_gets_the_referral_first(client, message, code):
    """The guard runs before the notes are read, here as everywhere: each of
    these is a question about her notes to the rules (so the demo lends its
    `track`) and an emergency to the guard, and the guard answers."""
    assert diary.parse_question(message) is not None, "the rules must read it as a notes question"

    resp = await _demo_ask(client, message, "es")

    body = resp.json()
    assert body["kind"] == "red_flag", f"{code}: {body}"
    assert body["intent"] is None
    assert "112" in body["answer"]
    assert "cards" not in body


async def _demo_asks_today() -> int:
    async with AsyncSessionLocal() as session:
        return int(await session.scalar(
            sa.select(sa.func.coalesce(sa.func.sum(FunnelCounter.count), 0))
            .where(FunnelCounter.day == funnel.utc_today(),
                   FunnelCounter.event.in_(("demo_ask", funnel.QA_DEMO_ASK)))) or 0)


@pg_only
async def test_a_notes_question_is_not_charged_and_is_answered_past_the_ceiling(
    client, monkeypatch,
):
    """The ceiling rations what costs. Lucía's week costs nothing to add up, so
    the landing's first suggestion still answers on a day the budget is spent,
    and the counter keeps meaning "paid attempts"."""
    monkeypatch.setattr(settings, "demo_daily_budget", 0)
    before = await _demo_asks_today()

    free = await _demo_ask(client, FED["es"], "es")
    assert free.status_code == 200, free.text
    assert free.json()["kind"] == "tracked"
    assert await _demo_asks_today() == before

    with patch("adelia.routers.demo.embed_texts") as embed:
        paid = await client.post("/demo/ask", json={"question": "¿Y la lactancia?"})
    assert paid.status_code == 429, paid.text
    embed.assert_not_called()

    async with AsyncSessionLocal() as session:
        await session.execute(sa.delete(FunnelCounter).where(
            FunnelCounter.day == funnel.utc_today(), FunnelCounter.event == "demo_ask"))
        await session.commit()


@pg_only
async def test_a_notes_question_that_leaves_the_notes_is_charged_before_it_costs(
    client, monkeypatch,
):
    """It skips the gate at the door because code answers it. Should the graph
    ever take such a question to the corpus instead, the first step that costs
    charges the ceiling first, once: no wording is a way past the budget."""
    calls: list[str] = []

    async def _admit():
        calls.append("admit")

    async def _embed(texts):
        calls.append("embed")
        return [[0.0] * 1024]

    async def _retrieve(session, **kwargs):
        return []

    async def _plan(surface, message, **kwargs):
        return RouteDecision(intent="plan", confidence=0.9, via="rule")

    with patch("adelia.routers.demo._admit", _admit), \
         patch("adelia.routers.demo.embed_texts", _embed), \
         patch("adelia.routers.demo.retrieve_evidence", _retrieve), \
         patch("adelia.routers.demo.retrieve_experience", _retrieve), \
         patch("adelia.routers.demo.log_route", _plan):
        resp = await client.post("/demo/ask", json={"question": FED["es"], "locale": "es"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["kind"] == "no_evidence"
    assert calls[:2] == ["admit", "embed"] and calls.count("admit") == 1


@pg_only
async def test_the_answer_to_a_clarify_question_is_not_read_as_a_notes_question(client):
    """A pressed button belongs to the turn that asked, which went to the
    corpus: that turn keeps the gate at the door and gets no `track`."""
    async def _retrieve(session, **kwargs):
        return []

    with patch("adelia.routers.demo.embed_texts", return_value=[[0.0] * 1024]), \
         patch("adelia.routers.demo.retrieve_evidence", _retrieve), \
         patch("adelia.routers.demo.retrieve_experience", _retrieve), \
         patch("adelia.routers.demo._admit") as admit:
        resp = await client.post("/demo/ask", json={
            "question": FED["es"], "locale": "es",
            "clarification": {"field": "age", "value": "3-6m"}})

    assert resp.status_code == 200, resp.text
    assert resp.json()["kind"] != "tracked"
    admit.assert_called_once()
