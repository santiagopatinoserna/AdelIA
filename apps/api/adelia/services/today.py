"""What is due today with this child (vision note 2026-10-22).

A mother wants to feel accompanied: one glance at the home screen answers
"what is due today, what must I not forget". It is read-only and computed
here from three sources, nothing invented and nothing phrased as advice:

1. Vaccines overdue or due within a month, from the country calendar
   (`agent/pediatrics`) against the child's age, her vaccination card
   (`immunization` entities) and the doses she noted in the chat
   (`observations` of kind `vaccine`).
2. The latest observation of today or yesterday, with the previous
   comparable reading ("ayer 37,2 °C, hoy 37,8 °C").
3. The "No olvides" line of the last plan the chat stored in the last 7 days.

Every read is scoped (`services/scope`): a mother of two never sees Adel's
temperature under "Hoy con Nora". The plan line comes from the sessions of
this child (`chat_sessions.profile_id`, 0024). A session from before that
column has no child: it counts only when the account has a single child, and
with two it cannot be attributed and is skipped rather than guessed.

Guardar shows one of them in one line, `line`, with a link to all of them,
`items` (2026-12-15). The whole card stood between the greeting and the
field: seven doses not noted were eight lines of vaccine names, on the screen
where she had come to write down a feed.

Nothing applies: `items` is empty, `line` is None and the web renders
nothing. No empty state and no filler, by design.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

# record's label, number and clock helpers: the card must read exactly like
# the line the record node answered with when she noted the value.
from adelia.agent import record
from adelia.agent.pediatrics import VaccineStatus, resolve_country, vaccine_status
from adelia.db import AsyncSessionLocal
from adelia.enrichment.profile_service import age_in_months, get_profile_facts
from adelia.models import ChatMessage, ChatSession, Entity, Observation, Profile
from adelia.services.answer_contract import PLAN_HEADINGS
from adelia.services.observations import previous_comparable
from adelia.services.scope import Scope

#: "Due soon" on the home card is one month, not the tool's two: the card
#: answers "today", and a dose six weeks away is noise next to a temperature.
DUE_WINDOW_MONTHS = 1

_LANG = ("es", "en", "fr")

_VACCINE_DUE = {"es": "Le toca pronto", "en": "Due soon", "fr": "Bientôt à faire"}
_VACCINE_OVERDUE = {
    "es": "Sin anotar y ya tocaba",
    "en": "Not noted and already due",
    "fr": "Pas notée et déjà due",
}
_VACCINE_GIVEN = {
    "es": "Si está puesta, dímelo y lo apunto.",
    "en": "If it was given, tell me and I will note it.",
    "fr": "Si elle est faite, dites-le-moi et je la note.",
}
#: The same doses, counted, for the one line of Guardar: one and several.
_PENDING_COUNT = {
    "es": ("1 vacuna pendiente", "{n} vacunas pendientes"),
    "en": ("1 vaccine pending", "{n} vaccines pending"),
    "fr": ("1 vaccin en attente", "{n} vaccins en attente"),
}
_SOON_COUNT = {
    "es": ("1 vacuna dentro de poco", "{n} vacunas dentro de poco"),
    "en": ("1 vaccine due soon", "{n} vaccines due soon"),
    "fr": ("1 vaccin bientôt à faire", "{n} vaccins bientôt à faire"),
}
_AT_MONTHS = {"es": "a los {m} meses", "en": "at {m} months", "fr": "à {m} mois"}


def _lang(locale: str) -> str:
    return locale if locale in _LANG else "es"


async def _administered(session: AsyncSession, scope: Scope) -> list[str]:
    """Every dose the record shows: her card's entities and the ones she noted."""
    entities = await session.scalars(
        sa.select(Entity.name)
        .where(*scope.where(Entity), Entity.entity_type == "immunization",
               Entity.deleted_at.is_(None))
        .limit(200)
    )
    noted = await session.scalars(
        sa.select(Observation.text)
        # Counted: a dose noted under no child must not tick both siblings' list.
        .where(*scope.where_counted(Observation), Observation.kind == "vaccine")
        .limit(200)
    )
    return [*entities, *noted]


def _shown_doses(statuses: list[VaccineStatus], age_months: int) -> list[VaccineStatus]:
    """The overdue doses, or with none the ones due within the window.

    One choice for the names and for the count: "7 vacunas pendientes" must
    open on those seven.
    """
    soon = [s for s in statuses if s.overdue or s.due_month <= age_months + DUE_WINDOW_MONTHS]
    return [s for s in soon if s.overdue] or soon


def _vaccine_count(statuses: list[VaccineStatus], age_months: int, lang: str) -> str:
    """"2 vacunas pendientes": the item below, counted. Called only when there is one."""
    shown = _shown_doses(statuses, age_months)
    one, several = (_PENDING_COUNT if shown[0].overdue else _SOON_COUNT)[lang]
    return one if len(shown) == 1 else several.format(n=len(shown))


def _vaccine_item(statuses: list[VaccineStatus], age_months: int, lang: str) -> dict | None:
    shown = _shown_doses(statuses, age_months)
    if not shown:
        return None
    late = shown[0].overdue
    # One age per visit, not one per dose: the three doses of the 2-month visit
    # read as a single line a mother can scan, and the names keep their own
    # commas, so the separator between names is a middle dot.
    by_month: dict[int, list[str]] = {}
    for s in shown:
        by_month.setdefault(s.due_month, []).append(s.name)
    names = "; ".join(
        f"{' · '.join(group)} ({_AT_MONTHS[lang].format(m=month)})"
        for month, group in sorted(by_month.items())
    )
    lead = (_VACCINE_OVERDUE if late else _VACCINE_DUE)[lang]
    close = _VACCINE_GIVEN[lang] if late else None
    colon = " : " if lang == "fr" else ": "
    # The sentence, and the same words in pieces: the page draws a list by visit,
    # since seven doses in a sentence are eight lines nobody can tick off.
    return {"kind": "vaccine", "text": f"{lead}{colon}{names}.{f' {close}' if close else ''}",
            "tone": "warn" if late else "neutral", "lead": lead, "close": close,
            "visits": [{"at": _AT_MONTHS[lang].format(m=month), "names": group}
                       for month, group in sorted(by_month.items())]}


#: What the one line says first. A vaccine not noted and a line of her plan are
#: things to do; a reading is not, and it has the line only when nothing is.
_LINE_ORDER = ("vaccine", "remember", "observation")


def _line(items: list[dict], vaccines: str | None) -> dict | None:
    """The one line of Guardar: what is pending, or the last reading, or nothing.

    The first thing only, not a sum of all of them: the link beside it leads to
    every line, and "7 vacunas pendientes, 1 aviso" does not fit on a phone.
    """
    by_kind = {item["kind"]: item for item in items}
    for kind in _LINE_ORDER:
        if (item := by_kind.get(kind)) is not None:
            return {"kind": kind, "tone": item["tone"],
                    "text": vaccines if kind == "vaccine" else item["text"]}
    return None


async def _latest_reading(session: AsyncSession, scope: Scope, now: datetime) -> Observation | None:
    """The newest observation with a value, noted today or yesterday (in `now`'s zone)."""
    start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return await session.scalar(
        sa.select(Observation)
        .where(*scope.where_counted(Observation), Observation.value.is_not(None),
               Observation.observed_at >= start)
        .order_by(Observation.observed_at.desc())
        .limit(1)
    )


def _day_word(at: datetime, now: datetime, lang: str, *, with_time: bool) -> str:
    """"ayer", "hoy", "el 17/10", and the clock when two readings share a day.

    The record node's own words (`record._when_text`), not a copy of them. The
    copy that lived here never learned the year: once the record went back to
    birth (2026-11-24) the reading before today's weight could be a year old,
    and the card said «el 10/11 3,2 kg, hoy 9,8 kg» where the reply to the same
    note said «el 10/11/25».
    """
    return record._when_text(at, now, lang, with_time=with_time)


def _observation_item(latest: Observation, previous: Observation | None, lang: str,
                      now: datetime) -> dict:
    """"Temperatura: ayer 37,2 °C, hoy 37,8 °C." Same words the record node answers with."""
    last = record.as_draft(latest)
    same_day = (previous is not None
                and previous.observed_at.astimezone(now.tzinfo).date()
                == latest.observed_at.astimezone(now.tzinfo).date())
    parts = []
    if previous is not None and previous.unit == latest.unit:
        prev = record.as_draft(previous)
        parts.append(f"{_day_word(prev.observed_at, now, lang, with_time=same_day and prev.timed)} "
                     f"{record._value_text(prev, lang)}")
    parts.append(f"{_day_word(last.observed_at, now, lang, with_time=same_day and last.timed)} "
                 f"{record._value_text(last, lang)}")
    colon = " : " if lang == "fr" else ": "
    return {"kind": "observation", "tone": "neutral",
            "text": f"{record._KIND_LABEL[lang][last.kind]}{colon}{', '.join(parts)}."}


#: How far back the last plan counts as "the last plan". A line she read a
#: fortnight ago is not what she must not forget today.
PLAN_MAX_AGE = timedelta(days=7)
_CITATION = re.compile(r"\s*\[[^\]]*\]")
_HEADING = re.compile(r"^##\s+(.*?)\s*$", re.MULTILINE)


def remember_line(plan: str, lang: str) -> str | None:
    """The first bullet under the locale's "No olvides" heading, markers stripped.

    Same headings the plan contract writes (PLAN_HEADINGS), so the parser and
    the prompt cannot drift apart. The citation markers go: the card has no
    source list to point at, and "[ev_2]" on the home screen is noise.
    """
    heading = PLAN_HEADINGS[lang]["remember"]
    inside = False
    for line in plan.splitlines():
        if (m := _HEADING.match(line)) is not None:
            inside = m.group(1) == heading
            continue
        if inside and line.lstrip().startswith(("-", "*")):
            text = _CITATION.sub("", line.lstrip()[1:]).strip()
            if text:
                return text if text.endswith((".", "!", "?")) else text + "."
    return None


async def _last_plan_line(session: AsyncSession, user_id: UUID, profile_id: UUID | None,
                          lang: str, now: datetime) -> str | None:
    """The newest plan in this child's sessions, or in untagged ones when she has one child."""
    children = await session.scalar(
        sa.select(sa.func.count()).select_from(Profile)
        .where(Profile.user_id == user_id, Profile.relationship == "child",
               Profile.deleted_at.is_(None))
    )
    whose = [ChatSession.profile_id == profile_id] if profile_id is not None else []
    if (children or 0) <= 1:
        whose.append(ChatSession.profile_id.is_(None))
    if not whose:
        return None
    heading = PLAN_HEADINGS[lang]["remember"]
    content = await session.scalar(
        sa.select(ChatMessage.content)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(ChatMessage.user_id == user_id, ChatSession.user_id == user_id,
               sa.or_(*whose), ChatSession.deleted_at.is_(None),
               ChatMessage.role == "assistant",
               ChatMessage.created_at >= now - PLAN_MAX_AGE,
               ChatMessage.content.contains(f"## {heading}"))
        .order_by(ChatMessage.created_at.desc())
        .limit(1)
    )
    return remember_line(content, lang) if content else None


async def build_today(
    *, user_id: UUID, profile_id: UUID | None, locale: str, now: datetime
) -> dict:
    lang = _lang(locale)
    items: list[dict] = []
    vaccines = None
    async with AsyncSessionLocal() as session:
        facts = await get_profile_facts(session, user_id=user_id, profile_id=profile_id)
        if profile_id is not None and facts.profile_id is None:
            # Not her child (or deleted): an unknown profile must not widen the
            # read to her whole record, the fallback UNKNOWN_PROFILE would imply.
            return {"profile_id": None, "name": None, "line": None, "items": []}
        scope = Scope(user_id=user_id, profile_id=facts.profile_id)
        age = age_in_months(facts.date_of_birth, today=now.date())
        if age is not None:
            statuses = vaccine_status(
                age_months=age, country=resolve_country(None, lang),
                administered=await _administered(session, scope),
            )
            if (item := _vaccine_item(statuses, age, lang)) is not None:
                items.append(item)
                vaccines = _vaccine_count(statuses, age, lang)
        latest = await _latest_reading(session, scope, now)
        if latest is not None:
            previous = await previous_comparable(
                session, scope=scope, kind=latest.kind, before=latest.observed_at
            )
            items.append(_observation_item(latest, previous, lang, now))
        line = await _last_plan_line(session, user_id, facts.profile_id, lang, now)
        if line is not None:
            items.append({"kind": "remember", "text": line, "tone": "neutral"})
    return {"profile_id": str(facts.profile_id) if facts.profile_id else None,
            "name": facts.display_name, "line": _line(items, vaccines), "items": items}
