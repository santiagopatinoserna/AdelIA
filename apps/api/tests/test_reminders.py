"""Reminders (services/reminders, routers/daily): what has to be done today.

Santiago, 2026-12-21: «la mamá dice que todo es su carga mental». What is held
here: a reminder is due on its day and stays due until someone ticks it, a
daily one comes back tomorrow, the words pass the red flags before they are
kept, «agua» for a baby under six months comes back with CDC's line, each
child and each account has their own, and Telegram gets each one once, at its
hour. No model anywhere.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
import sqlalchemy as sa

from adelia.agent.graph import LOCAL_TZ
from adelia.config import settings
from adelia.db import AsyncSessionLocal
from adelia.models import Profile, Reminder, TelegramLink
from adelia.services import daily, reminders, telegram_diary

from tests.db_helpers import make_user
from tests.pg_gate import PG_AVAILABLE
from tests.test_auth import make_token

NOW = datetime(2026, 12, 21, 9, 30, tzinfo=LOCAL_TZ)
TODAY = NOW.date()
db = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")


@pytest.mark.parametrize("what,age,lang,note", [
    ("Darle agua", 4, "es", "Antes de los 6 meses"),
    ("water", 2, "en", "Before about 6 months"),
    ("un peu d\u2019eau", 5, "fr", "Avant 6 mois"),
    ("Darle agua", 6, "es", None),   # from six months on it is CDC's own advice
    ("Darle agua", None, "es", None),  # no date of birth: nothing to say
    ("Aguantar la siesta", 3, "es", None),  # a word that only starts like it
    ("Baño", 3, "es", None),
])
def test_water_for_a_baby_under_six_months_comes_with_cdcs_line(what, age, lang, note):
    got = reminders.water_note(what, age, lang)
    assert (got is None) if note is None else got.startswith(note)


async def _child(user_id, name="Nora", *, born=date(2026, 8, 9), default=True) -> Profile:
    async with AsyncSessionLocal() as session:
        profile = Profile(user_id=user_id, display_name=name, relationship="child",
                          date_of_birth=born, is_default=default)
        session.add(profile)
        await session.commit()
        await session.refresh(profile)
        return profile


async def _add(user_id, profile_id, what, *, at=None, repeat="once", now=NOW, locale="es"):
    return await reminders.add(user_id=user_id, profile_id=profile_id, what=what, at=at,
                               repeat=repeat, locale=locale, now=now)


async def _todo(user_id, profile_id, now=NOW):
    page = await daily.build_daily(user_id=user_id, profile_id=profile_id, locale="es", now=now)
    return [(r["text"], r["time"], r["done"]) for r in page["todo"]]


@db
async def test_today_s_list_is_by_hour_and_then_the_rest_in_the_order_written():
    user_id = await make_user()
    nora = await _child(user_id)
    await _add(user_id, nora.id, "  Baño  ", repeat="daily")
    await _add(user_id, nora.id, "Pediatra", at=time(10, 30))
    await _add(user_id, nora.id, "Vitamina D", at=time(9, 0), repeat="daily")
    await _add(user_id, nora.id, "Comprar pañales")

    assert await _todo(user_id, nora.id) == [
        ("Vitamina D", "09:00", False), ("Pediatra", "10:30", False),
        ("Baño", None, False), ("Comprar pañales", None, False)]


@db
async def test_a_daily_one_is_due_again_tomorrow_and_a_one_off_stays_until_ticked():
    user_id = await make_user()
    nora = await _child(user_id)
    bath = await _add(user_id, nora.id, "Baño", repeat="daily")
    nappies = await _add(user_id, nora.id, "Comprar pañales")
    tomorrow, after = NOW + timedelta(days=1), NOW + timedelta(days=2)

    assert await reminders.set_done(user_id=user_id, reminder_id=bath["id"], done=True,
                                    today=TODAY) is True
    assert await _todo(user_id, nora.id) == [("Baño", None, True), ("Comprar pañales", None, False)]
    # Tomorrow the bath is to do again; the nappies nobody bought are still due.
    assert await _todo(user_id, nora.id, tomorrow) == [
        ("Baño", None, False), ("Comprar pañales", None, False)]
    await reminders.set_done(user_id=user_id, reminder_id=nappies["id"], done=True,
                             today=tomorrow.date())
    assert ("Comprar pañales", None, True) in await _todo(user_id, nora.id, tomorrow)
    # Bought: gone the day after. And a tick can be taken back the same day.
    assert await _todo(user_id, nora.id, after) == [("Baño", None, False)]
    await reminders.set_done(user_id=user_id, reminder_id=nappies["id"], done=False,
                             today=tomorrow.date())
    assert len(await _todo(user_id, nora.id, after)) == 2


@db
async def test_a_warning_sign_is_not_kept_as_a_reminder():
    user_id = await make_user()
    nora = await _child(user_id)

    with pytest.raises(reminders.RedFlagInReminder):
        await _add(user_id, nora.id, "no respira bien y está azul")

    assert await _todo(user_id, nora.id) == []


@db
async def test_water_is_kept_and_the_page_carries_the_line_with_it():
    user_id = await make_user()
    nora = await _child(user_id)  # four months old

    item = await _add(user_id, nora.id, "Darle agua", repeat="daily")

    assert item["note"].startswith("Antes de los 6 meses")
    page = await daily.build_daily(user_id=user_id, profile_id=nora.id, locale="es", now=NOW)
    assert page["todo"][0]["note"] == item["note"]


@db
async def test_each_child_and_each_account_has_their_own():
    mine, other = await make_user(), await make_user()
    nora, adel = await _child(mine), await _child(mine, "Adel", default=False)
    theirs = await _child(other, "Leo")
    bath = await _add(mine, nora.id, "Baño", repeat="daily")

    assert await _todo(mine, adel.id) == []
    # Someone else's child, someone else's reminder: not found, nothing changed.
    assert await _add(other, nora.id, "Baño") is None
    assert await _add(mine, theirs.id, "Baño") is None
    assert await reminders.set_done(user_id=other, reminder_id=bath["id"], done=True,
                                    today=TODAY) is None
    assert await reminders.remove(user_id=other, reminder_id=bath["id"]) is False
    assert await _todo(mine, nora.id) == [("Baño", None, False)]
    assert await reminders.remove(user_id=mine, reminder_id=bath["id"]) is True
    assert await _todo(mine, nora.id) == []


@db
async def test_a_list_nobody_would_read_is_refused(monkeypatch):
    monkeypatch.setattr(reminders, "MAX_PER_CHILD", 2)
    user_id = await make_user()
    nora = await _child(user_id)
    await _add(user_id, nora.id, "Uno")
    await _add(user_id, nora.id, "Dos")

    with pytest.raises(reminders.TooMany):
        await _add(user_id, nora.id, "Tres")


@db
async def test_a_child_past_the_lists_still_has_today_s_reminders():
    user_id = await make_user()
    big = await _child(user_id, born=date(2023, 3, 1))
    await _add(user_id, big.id, "Dentista", at=time(17, 0))

    page = await daily.build_daily(user_id=user_id, profile_id=big.id, locale="es", now=NOW)

    assert page["reason"] == "beyond" and [r["text"] for r in page["todo"]] == ["Dentista"]


# --- by Telegram -----------------------------------------------------------------------

@pytest.fixture
def sent(monkeypatch):
    out: list[tuple[int, str]] = []

    async def fake(chat_id: int, text: str) -> bool:
        out.append((chat_id, text))
        return True

    monkeypatch.setattr(telegram_diary, "tg_send", fake)
    return out


async def _link(user_id, chat_id: int) -> None:
    async with AsyncSessionLocal() as session:
        session.add(TelegramLink(user_id=user_id, chat_id=chat_id, locale="es"))
        await session.commit()


def _mine(sent, chat_id):
    # The dev database is shared: other rows may be due in the same minute.
    return [text for chat, text in sent if chat == chat_id]


@db
async def test_telegram_gets_it_once_at_its_hour_and_not_when_it_is_done(sent):
    user_id = await make_user()
    chat = 7_000_000_000 + int(user_id.int % 1_000_000_000)
    await _link(user_id, chat)
    nora = await _child(user_id, "Nora <3")
    await _add(user_id, nora.id, "Vitamina D", at=time(9, 0), repeat="daily")
    done = await _add(user_id, nora.id, "Ya hecho", at=time(9, 0))
    await _add(user_id, nora.id, "Pediatra", at=time(10, 30))
    await _add(user_id, nora.id, "Sin hora")
    await reminders.set_done(user_id=user_id, reminder_id=done["id"], done=True, today=TODAY)
    at = lambda h, m: NOW.replace(hour=h, minute=m)  # noqa: E731

    await reminders.send_due(at(8, 59))
    assert _mine(sent, chat) == []
    await reminders.send_due(at(9, 0))
    await reminders.send_due(at(9, 1))
    # Once, with the child's name escaped: Telegram reads the message as HTML.
    assert _mine(sent, chat) == ["<b>Nora &lt;3</b>: Vitamina D"]
    await reminders.send_due(at(10, 31))
    assert _mine(sent, chat)[1:] == ["<b>Nora &lt;3</b>: Pediatra"]
    # The daily one goes out again tomorrow.
    await reminders.send_due(at(9, 2) + timedelta(days=1))
    assert _mine(sent, chat)[2:] == ["<b>Nora &lt;3</b>: Vitamina D"]


@db
async def test_an_hour_long_past_is_not_sent_and_no_chat_means_no_message(sent):
    linked, unlinked = await make_user(), await make_user()
    chat = 7_000_000_000 + int(linked.int % 1_000_000_000)
    await _link(linked, chat)
    nora, leo = await _child(linked), await _child(unlinked, "Leo")
    await _add(linked, nora.id, "Vitamina D", at=time(9, 0))
    await _add(unlinked, leo.id, "Vitamina D", at=time(9, 30))

    # The server was down at nine: at ten the hour has passed.
    assert await reminders.send_due(NOW.replace(hour=10, minute=0)) >= 0
    await reminders.send_due(NOW)
    assert _mine(sent, chat) == []
    async with AsyncSessionLocal() as session:
        row = await session.scalar(sa.select(Reminder).where(Reminder.profile_id == leo.id))
    assert row.sent_on is None


# --- over HTTP -------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _signed_and_selling(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret", "test-secret")
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_gate")


def _auth(user_id) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(sub=str(user_id))}"}


@db
async def test_write_tick_and_delete_over_http_and_the_export_carries_them(client):
    user_id = await make_user()
    nora = await _child(user_id)
    headers = _auth(user_id)

    made = await client.post("/daily/reminders", headers=headers, json={
        "profile_id": str(nora.id), "text": "Vitamina D", "time": "09:00", "repeat": "daily"})
    assert made.status_code == 201, made.text
    item = made.json()
    assert (item["text"], item["time"], item["repeat"], item["done"]) == (
        "Vitamina D", "09:00", "daily", False)

    ticked = await client.post(f"/daily/reminders/{item['id']}/done", headers=headers,
                               json={"done": True})
    assert ticked.json() == {"id": item["id"], "done": True}
    page = (await client.get("/daily", headers=headers,
                             params={"profile_id": str(nora.id)})).json()
    assert [(r["text"], r["done"]) for r in page["todo"]] == [("Vitamina D", True)]

    exported = (await client.get("/users/me/export", headers=headers)).json()
    assert [(r["text"], r["time"], r["repeat"]) for r in exported["adelia"]["reminders"]] == [
        ("Vitamina D", "09:00", "daily")]

    gone = f"/daily/reminders/{item['id']}"
    assert (await client.delete(gone, headers=headers)).status_code == 204
    assert (await client.delete(gone, headers=headers)).status_code == 404


@db
async def test_what_the_route_refuses(client):
    user_id, other = await make_user(), await make_user()
    nora = await _child(user_id)
    body = {"profile_id": str(nora.id), "text": "Baño"}

    assert (await client.post("/daily/reminders", json=body)).status_code == 401
    assert (await client.post("/daily/reminders", headers=_auth(other),
                              json=body)).status_code == 404
    flagged = await client.post("/daily/reminders", headers=_auth(user_id),
                                json={**body, "text": "no respira bien y está azul"})
    assert (flagged.status_code, flagged.json()["detail"]) == (422, "red_flag")
    for bad in ({"text": "   "}, {"text": "x" * 81}, {"repeat": "weekly"}, {"time": "25:00"}):
        res = await client.post("/daily/reminders", headers=_auth(user_id), json={**body, **bad})
        assert res.status_code == 422, bad
