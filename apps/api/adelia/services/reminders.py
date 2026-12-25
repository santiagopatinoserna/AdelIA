"""Reminders: the list of what has to be done today for a child.

Santiago, 2026-12-21: an assistant for fathers who are «algo perdidos con los
bebés», where «la mamá dice que todo es su carga mental». The load is the
remembering: the bath, the drops, the appointment at 10:30. Here either parent
writes it once and it is on the page of whoever opens it, to tick.

Rules, all in code:

* A reminder is a title, 80 characters, not a note. What a parent writes in
  it passes the red flags first (clinical/red_flags), like every field that
  takes their words: «no respira bien» is not something to be reminded of, and
  the route refuses it and sends them to the field that answers.
* Water. A reminder that says «agua» for a baby under 6 months is kept (it
  may be the parent's own glass) and comes back with one line: before about 6
  months babies are given breast milk or formula only. CDC says it on its 2
  and 4 month pages; nothing else here gives advice.
* `daily` is due every day from its first; `once` on its day and, if nobody
  ticked it, every day after until someone does: a thing not done does not
  stop being due because it is midnight.
* With an hour and a linked Telegram chat it goes out once, at that hour
  (`send_due`, called every minute by main). Without either it is on the page
  and nowhere else, and the page says so.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime, time, timedelta
from uuid import UUID

import sqlalchemy as sa

from adelia.clinical import red_flags
from adelia.db import AsyncSessionLocal
from adelia.enrichment.profile_service import age_in_months, get_profile_facts
from adelia.models import REMINDER_MAX_CHARS, REMINDER_REPEATS, Profile, Reminder, TelegramLink

#: Most reminders one child can have. A list longer than this is not read.
MAX_PER_CHILD = 30
#: How late a reminder may still go out. The loop runs every minute; this
#: covers a restart, and after it the hour has passed and a message would lie.
SEND_WINDOW = timedelta(minutes=15)
#: CDC, 2 and 4 months: «Babies are not ready for other foods, water or other
#: drinks for about the first 6 months of life.»
NO_WATER_BEFORE_MONTHS = 6
_WATER = re.compile(r"\b(agua|water|eau)\b", re.IGNORECASE)
_WATER_NOTE = {
    "es": "Antes de los 6 meses, más o menos, a un bebé no se le da agua: solo leche materna "
          "o de fórmula (CDC).",
    "en": "Before about 6 months a baby is not given water: breast milk or formula only (CDC).",
    "fr": "Avant 6 mois environ, on ne donne pas d’eau à un bébé : seulement du lait maternel "
          "ou infantile (CDC).",
}


class RedFlagInReminder(Exception):
    """The words are a warning sign, not a reminder."""


class TooMany(Exception):
    """The child already has MAX_PER_CHILD reminders."""


def water_note(what: str, age_months: int | None, lang: str) -> str | None:
    if age_months is None or age_months >= NO_WATER_BEFORE_MONTHS or not _WATER.search(what):
        return None
    return _WATER_NOTE.get(lang, _WATER_NOTE["es"])


def _due(today: date):
    """The reminders of a child that are on today's list."""
    return sa.or_(
        sa.and_(Reminder.repeat == "daily", Reminder.day <= today),
        sa.and_(Reminder.repeat == "once", Reminder.day <= today,
                sa.or_(Reminder.done_on.is_(None), Reminder.done_on == today)),
    )


def _item(row: Reminder, today: date, age_months: int | None, lang: str) -> dict:
    return {"id": str(row.id), "text": row.what, "repeat": row.repeat,
            "time": row.at.strftime("%H:%M") if row.at else None,
            "done": row.done_on == today, "note": water_note(row.what, age_months, lang)}


async def list_today(session, *, profile_id: UUID, today: date, age_months: int | None,
                     lang: str) -> list[dict]:
    """Today's list for one child: with an hour first, by hour; then the rest."""
    rows = await session.scalars(
        sa.select(Reminder)
        .where(Reminder.profile_id == profile_id, _due(today))
        .order_by(Reminder.at.asc().nulls_last(), Reminder.created_at)
    )
    return [_item(row, today, age_months, lang) for row in rows]


async def add(*, user_id: UUID, profile_id: UUID, what: str, at: time | None, repeat: str,
              locale: str, now: datetime) -> dict | None:
    """Write one reminder. None when the child is not this account's."""
    what = " ".join(what.split())[:REMINDER_MAX_CHARS]
    if not what or repeat not in REMINDER_REPEATS:
        raise ValueError("empty reminder or unknown repeat")
    async with AsyncSessionLocal() as session:
        facts = await get_profile_facts(session, user_id=user_id, profile_id=profile_id)
        if facts.profile_id is None:
            return None
        age = age_in_months(facts.date_of_birth, today=now.date())
        if red_flags.detect(what, locale=locale, age_months=age) is not None:
            raise RedFlagInReminder(what)
        count = await session.scalar(
            sa.select(sa.func.count()).select_from(Reminder)
            .where(Reminder.profile_id == facts.profile_id))
        if (count or 0) >= MAX_PER_CHILD:
            raise TooMany
        row = Reminder(user_id=user_id, profile_id=facts.profile_id, what=what, at=at,
                       repeat=repeat, day=now.date())
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return _item(row, now.date(), age, locale if locale in _WATER_NOTE else "es")


async def set_done(*, user_id: UUID, reminder_id: UUID, done: bool, today: date) -> bool | None:
    """Tick or untick for today. None when it is not this account's."""
    async with AsyncSessionLocal() as session:
        row = await session.scalar(
            sa.select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user_id))
        if row is None:
            return None
        row.done_on = today if done else None
        await session.commit()
    return done


async def remove(*, user_id: UUID, reminder_id: UUID) -> bool:
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            sa.delete(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user_id))
        await session.commit()
    return bool(result.rowcount)


async def send_due(now: datetime) -> int:
    """Send by Telegram the reminders whose hour has just come. Returns how many.

    Once a day each: marked as sent in the same transaction that reads them,
    before anything is sent, and no session is held while Telegram answers
    (CLAUDE.md, pool exhaustion). A message that fails is not tried again: a
    reminder for 10:30 that arrives at 11:10 is wrong, and it is on the page.
    """
    from adelia.services.telegram_diary import tg_send

    today, clock = now.date(), now.time().replace(tzinfo=None)
    since = (now - SEND_WINDOW).time().replace(tzinfo=None)
    if since > clock:  # the window crosses midnight: yesterday's hours are not today's
        since = time(0, 0)
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            sa.select(Reminder, TelegramLink.chat_id, Profile.display_name)
            .join(TelegramLink, TelegramLink.user_id == Reminder.user_id)
            .join(Profile, Profile.id == Reminder.profile_id)
            .where(_due(today), Reminder.at.is_not(None), Reminder.at <= clock,
                   Reminder.at >= since, Profile.deleted_at.is_(None),
                   sa.or_(Reminder.sent_on.is_(None), Reminder.sent_on != today),
                   sa.or_(Reminder.done_on.is_(None), Reminder.done_on != today))
        )).all()
        messages = []
        for row, chat_id, name in rows:
            row.sent_on = today
            messages.append((int(chat_id), f"<b>{html.escape(name or '')}</b>: "
                                           f"{html.escape(row.what)}"))
        await session.commit()
    sent = 0
    for chat_id, text in messages:
        sent += int(await tg_send(chat_id, text))
    return sent


__all__ = ["MAX_PER_CHILD", "RedFlagInReminder", "TooMany", "add", "list_today", "remove",
           "send_due", "set_done", "water_note"]
