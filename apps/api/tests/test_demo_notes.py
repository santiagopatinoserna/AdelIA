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
* the notes never reach a model: the sums are the code's.

No model is called anywhere here (CI has no keys).
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from jose import jwt

from adelia.agent.graph import LOCAL_TZ
from adelia.config import settings
from adelia.db import AsyncSessionLocal
from adelia.demo.fixture import DEMO_LOCALES, demo_notes, demo_patient_context
from adelia.models import Observation

from tests.pg_gate import PG_AVAILABLE

pg_only = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")

MESSAGES = Path(__file__).resolve().parents[2] / "web" / "messages"
TODAY = date(2026, 12, 15)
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
