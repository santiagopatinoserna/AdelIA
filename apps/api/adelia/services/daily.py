"""Día a día: what children her age do, one idea for today, and what she ticks.

Santiago, 2026-12-21: beyond health, a part of AdelIA for education, day by day,
made for parents, about their own baby, where it tells them what is new and
they tell it back. Design and decisions: docs/specs/DIA_A_DIA.md.

Three things on one page, all picked by code and none written by a model:

1. **The list she has reached and the one that comes next.** CDC's «Learn the
   Signs. Act Early.» lists, word for word (agent/data/milestones_cdc.json):
   what most children, 75% or more, do by 2, 4, 6, 9, 12, 15, 18 and 24 months.
   A child of 4 months and 12 days sees the list of 4 months to tick and the
   list of 6 as what is coming.
2. **What to play today and one piece of advice**, from the same pages («what
   you can do for your 4-month-old»). The day of her life picks them, so they
   are the same all day, others tomorrow, and nothing is stored to remember
   which. «Otro juego» shows the next game of her age.
3. **What she says back.** «Ya lo hace» on a line is a note (`observations`,
   kind `milestone`, the line's id in `code`), so it shows in Historial under
   its day and leaves with her export, like everything else she noted.

4. **What has to be done today** (services/reminders): the list either
   parent wrote, to tick, and the doses not noted, counted as Guardar counts
   them.

What it does not do, on purpose:

* It gives no verdict. An unticked line means she has not said, never that the
  child cannot. Under a reached list with unticked lines goes CDC's own
  sentence (talk to the doctor, do not wait), and under every list that it is
  not a screening test: CDC says both on each page.
* It never reads a sibling's ticks: they are read with the child's own id, not
  through `Scope.where`, which also returns rows filed under no child.
* It shows nothing past the lists it holds. From 30 months on there is no CDC
  list here and the page says so instead of asking a four-year-old's mother
  whether he kicks a ball.

A baby born before 37 weeks is read at her corrected age until she is two, as
her growth is (agent/pediatrics.growth_age) and as CDC's own Milestone Tracker
does. Every clinical rule keeps the calendar age; this is not one.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from adelia.agent.pediatrics import CORRECT_UNTIL_MONTHS, PRETERM_BEFORE_WEEKS, TERM_WEEKS
from adelia.agent.record import MIDDAY
from adelia.db import AsyncSessionLocal
from adelia.enrichment.profile_service import age_in_months, get_profile_facts
from adelia.models import Observation, TelegramLink
from adelia.services import reminders
from adelia.services.today import build_today

_DATA = Path(__file__).resolve().parents[1] / "agent" / "data"
_LANG = ("es", "en", "fr")
KIND = "milestone"
SOURCE = "daily"
#: From this age on there is no list to show: CDC's next one is at 30 months and
#: this product is for the first two years.
BEYOND_MONTHS = 30

#: Ideas that are right in the United States and wrong here. Three give the
#: number of the US Poison Help Line, which a mother in Madrid cannot call; two
#: give an amount of juice in ounces, and an amount of anything to feed a baby
#: is her pediatrician's to give, not this page's. CDC's words are not edited:
#: the idea is left out whole.
SKIPPED_IDEAS = frozenset({"9.tip21", "12.tip05", "15.tip14", "12.tip09", "15.tip13"})


#: The ideas that are not a game: how to feed, put to sleep, calm, keep safe or
#: look after oneself. Read one by one on 2026-12-21. The rest are things to do
#: WITH the child today (peekaboo, tummy time, a book, a ball), and those are
#: what «Hoy jugamos» offers; these come one a day as «Un consejo». The five
#: of SKIPPED_IDEAS are here too and are shown nowhere.
CARE_IDEAS = frozenset({
    *(f"2.tip{n:02d}" for n in (4, 5, 6, 8, 9, 10, 11, 12, 14, 15, 17)),
    *(f"4.tip{n:02d}" for n in (5, 6, 8, 9, 14)),
    *(f"6.tip{n:02d}" for n in (5, 8, 9, 10, 11)),
    *(f"9.tip{n:02d}" for n in (8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 21, 22)),
    *(f"12.tip{n:02d}" for n in (1, 4, 5, 8, 9, 10, 11, 13, 14, 17)),
    *(f"15.tip{n:02d}" for n in (4, 7, 8, 9, 10, 12, 13, 14)),
    *(f"18.tip{n:02d}" for n in (1, 3, 5, 6, 7, 8, 9, 10, 11, 13, 18)),
    *(f"24.tip{n:02d}" for n in (2, 7, 8, 9, 13, 18)),
})


def _lang(locale: str) -> str:
    return locale if locale in _LANG else "es"


@lru_cache(maxsize=1)
def catalogue() -> list[dict]:
    """Every age with its milestones and ideas, each with es, en and fr.

    English is CDC's, word for word (scripts/build_milestones.py). French is
    AdelIA's translation and Spanish AdelIA's adaptation of CDC's own Spanish
    (Santiago, 2026-12-21: written for parents here, who are spoken to as «tú»
    and do not say «voltea» or «piso»). Both are kept in their own files so
    nobody takes them for CDC's, and the page says which is which.
    """
    ages = json.loads((_DATA / "milestones_cdc.json").read_text(encoding="utf-8"))["ages"]
    french = json.loads((_DATA / "milestones_cdc_fr.json").read_text(encoding="utf-8"))["text"]
    spanish = json.loads((_DATA / "milestones_cdc_es.json").read_text(encoding="utf-8"))["text"]
    for age in ages:
        for entry in (*age["milestones"], *age["tips"]):
            entry["fr"] = french[entry["id"]]
            # What a parent in Spain reads is AdelIA's adaptation («tú», «gira la
            # cabeza»); CDC's own sentence («usted», «voltea») stays beside it.
            entry["es_cdc"], entry["es"] = entry["es"], spanish[entry["id"]]
    return ages


@lru_cache(maxsize=1)
def _by_id() -> dict[str, dict]:
    return {m["id"]: m for age in catalogue() for m in age["milestones"]}


def milestone_text(milestone_id: str, locale: str) -> str | None:
    """The sentence of one milestone, or None for an id the lists do not hold."""
    entry = _by_id().get(milestone_id)
    return entry[_lang(locale)] if entry else None


# --- her age ------------------------------------------------------------------------

def reference_date(born: date, today: date, gestational_weeks: int | None) -> tuple[date, bool]:
    """The day her months are counted from, and whether prematurity was taken off.

    The day she was due (40 weeks) for a baby born before 37 weeks who is not
    yet two by the calendar; her birthday for everyone else.
    """
    preterm = gestational_weeks is not None and gestational_weeks < PRETERM_BEFORE_WEEKS
    if not preterm or (age_in_months(born, today=today) or 0) >= CORRECT_UNTIL_MONTHS:
        return born, False
    return born + timedelta(days=(TERM_WEEKS - gestational_weeks) * 7), True


def turns(since: date, months: int) -> date:
    """The day a child counted from `since` turns `months` months."""
    year, month = since.year + (since.month - 1 + months) // 12, (since.month - 1 + months) % 12 + 1
    day = since.day
    while True:  # the 31st in a month of 30: her month turns on its last day
        try:
            return date(year, month, day)
        except ValueError:
            day -= 1


def _months_and_days(since: date, today: date) -> tuple[int, int]:
    """Whole months since `since` and the days after the last of them."""
    months = age_in_months(since, today=today) or 0
    return months, (today - turns(since, months)).days


_UNITS = {
    "es": {"y": ("año", "años"), "m": ("mes", "meses"), "d": ("día", "días"), "and": " y "},
    "en": {"y": ("year", "years"), "m": ("month", "months"), "d": ("day", "days"),
           "and": " and "},
    "fr": {"y": ("an", "ans"), "m": ("mois", "mois"), "d": ("jour", "jours"), "and": " et "},
}


def age_text(months: int, days: int, lang: str) -> str:
    """«12 días», «4 meses y 12 días», «2 años y 1 mes». Two units at most."""
    units = _UNITS[lang]

    def part(n: int, unit: str) -> str:
        return f"{n} {units[unit][0 if n == 1 else 1]}"

    if months >= 24:
        years, rest = divmod(months, 12)
        parts = [part(years, "y"), *([part(rest, "m")] if rest else [])]
    elif months >= 1:
        parts = [part(months, "m"), *([part(days, "d")] if days else [])]
    else:
        parts = [part(days, "d")]
    return units["and"].join(parts)


# --- wording ------------------------------------------------------------------------

_AT = {"es": "a los {m} meses", "en": "by {m} months", "fr": "à {m} mois"}
#: CDC, on every page: «If your child is not meeting one or more milestones, has
#: lost skills he or she once had, or you have other concerns, act early. Talk
#: with your child's doctor». Its urgency is CDC's («Don't wait»), not softened.
_ACT_EARLY = {
    "es": ("Es lo que hace la mayoría de los niños (3 de cada 4 o más) {at}. Si hay algo que "
           "todavía no hace, o ha dejado de hacer algo que hacía, coméntalo con su pediatra "
           "sin esperar a la próxima revisión."),
    "en": ("This is what most children (3 in 4 or more) do {at}. If there is something your "
           "child does not do yet, or has stopped doing something they used to do, talk to "
           "their pediatrician without waiting for the next check-up."),
    "fr": ("C’est ce que font la plupart des enfants (3 sur 4 ou plus) {at}. S’il y a quelque "
           "chose que ton enfant ne fait pas encore, ou qu’il ne fait plus, parles-en à son "
           "pédiatre sans attendre la prochaine visite."),
}
#: CDC: «materials are not a substitute for standardized, validated developmental
#: screening tools».
_NOT_A_TEST = {
    "es": "Estas listas sirven para seguir su desarrollo. No son una prueba ni sustituyen "
          "a su pediatra.",
    "en": "These lists help you follow their development. They are not a test and do not "
          "replace their pediatrician.",
    "fr": "Ces listes servent à suivre son développement. Ce n’est pas un test et elles ne "
          "remplacent pas son pédiatre.",
}
_CORRECTED = {
    "es": "Nació en la semana {weeks}: las listas se leen a su edad corregida, {age}.",
    "en": "Born at {weeks} weeks: the lists are read at their corrected age, {age}.",
    "fr": "Naissance à {weeks} semaines d’aménorrhée : les listes se lisent à son âge "
          "corrigé, {age}.",
}
_NOTE = {"es": "Ya lo hace", "en": "Does it now", "fr": "Sait le faire"}
_SOURCE = {
    "es": "CDC, «Aprenda los signos. Reaccione pronto.», adaptado por AdelIA",
    "en": "CDC, “Learn the Signs. Act Early.”",
    "fr": "CDC, « Learn the Signs. Act Early. », traduit par AdelIA",
}


#: What is new today, one line each. A parent who opens the page every day
#: should see that the day counts: a month turned, a list reached, how far the
#: next one is. Dates only: nothing here is about how the child is doing.
_TURNS = {"es": "Hoy cumple {age}.", "en": "{age} old today.", "fr": "{age} aujourd’hui."}
_NEW_LIST = {
    "es": "Desde hoy tiene lista nueva: la de los {m} meses.",
    "en": "A new list from today: the one for {m} months.",
    "fr": "Une nouvelle liste à partir d’aujourd’hui : celle des {m} mois.",
}
_NEXT_LIST = {
    "es": ("Mañana llega la lista de los {m} meses.",
           "Faltan {d} días para la lista de los {m} meses."),
    "en": ("The list for {m} months comes tomorrow.",
           "{d} days until the list for {m} months."),
    "fr": ("La liste des {m} mois arrive demain.",
           "Encore {d} jours avant la liste des {m} mois."),
}


def news_for(since: date, today: date, lang: str) -> list[str]:
    """Today's lines for a child whose months are counted from `since`."""
    months, days = _months_and_days(since, today)
    reached, coming = stages(months)
    lines = []
    if days == 0 and months >= 1:
        lines.append(_TURNS[lang].format(age=age_text(months, 0, lang)))
        if reached is not None and reached["months"] == months:
            lines.append(_NEW_LIST[lang].format(m=months))
    if coming is not None:
        left = (turns(since, coming["months"]) - today).days
        one, several = _NEXT_LIST[lang]
        lines.append(one.format(m=coming["months"]) if left == 1
                     else several.format(d=left, m=coming["months"]))
    return lines


# --- the page -----------------------------------------------------------------------

def stages(months: int) -> tuple[dict | None, dict | None]:
    """The list she has reached and the next one, for an age in whole months."""
    ages = catalogue()
    reached = [a for a in ages if a["months"] <= months]
    coming = [a for a in ages if a["months"] > months]
    return (reached[-1] if reached else None), (coming[0] if coming else None)


def _ideas(months: int) -> tuple[list[dict], list[dict]]:
    """The games and the pieces of advice of the list reached, in CDC's order.

    Before two months they are those of two months, the first page CDC has:
    talking to her, tummy time while she is awake, holding her.
    """
    reached, coming = stages(months)
    shown = [t for t in (reached or coming)["tips"] if t["id"] not in SKIPPED_IDEAS]
    return ([t for t in shown if t["id"] not in CARE_IDEAS],
            [t for t in shown if t["id"] in CARE_IDEAS])


def play_for(months: int, day_of_life: int, lang: str) -> list[dict]:
    """Every game of her age, today's first: «Otro juego» shows the next one.

    The day of her life picks the first, so it is the same all day, another
    one tomorrow, and nothing is stored to remember which.
    """
    games, _ = _ideas(months)
    start = day_of_life % len(games)
    return [{"id": t["id"], "text": t[lang]} for t in (*games[start:], *games[:start])]


def tip_for(months: int, day_of_life: int, lang: str) -> dict:
    """Today's piece of advice, one a day in turn like the game."""
    _, care = _ideas(months)
    tip = care[day_of_life % len(care)]
    return {"id": tip["id"], "text": tip[lang]}


def _stage(age: dict, done: set[str], lang: str, *, act_early: bool) -> dict:
    items = [{"id": m["id"], "area": m["area"], "text": m[lang], "done": m["id"] in done}
             for m in age["milestones"]]
    at = _AT[lang].format(m=age["months"])
    # Always with the reached list, ticked or not: the page shows it while a
    # line is unticked, and she can untick one without asking again.
    return {"months": age["months"], "at": at, "items": items,
            "note": _ACT_EARLY[lang].format(at=at) if act_early else None}


def known_before(done: set[str], shown: set[str], lang: str) -> list[dict]:
    """What is ticked from lists the page no longer shows, oldest list first.

    «Ya sabe» is everything a parent has ticked for this child, and a child
    of nine months had the list of four ticked five months ago.
    """
    return [{"id": m["id"], "area": m["area"], "text": m[lang], "done": True}
            for age in catalogue() for m in age["milestones"]
            if m["id"] in done and m["id"] not in shown]


async def _ticked(session, profile_id: UUID) -> set[str]:
    rows = await session.scalars(
        sa.select(Observation.code)
        .where(Observation.profile_id == profile_id, Observation.kind == KIND,
               Observation.code.is_not(None))
    )
    return set(rows)


def _empty(facts, *, reason: str) -> dict:
    return {"profile_id": str(facts.profile_id) if facts.profile_id else None,
            "name": facts.display_name, "age": None, "reason": reason, "news": [], "todo": [], "telegram": False,
            "vaccines": None, "play": [], "tip": None, "reached": None, "coming": None,
            "known_before": [], "disclaimer": None, "source": None}


async def build_daily(*, user_id: UUID, profile_id: UUID | None, locale: str,
                      now: datetime) -> dict | None:
    """The page for one child today, or None when the id is not a child of hers."""
    lang = _lang(locale)
    today = now.date()
    async with AsyncSessionLocal() as session:
        facts = await get_profile_facts(session, user_id=user_id, profile_id=profile_id)
        if facts.profile_id is None:
            # No child at all, or an id that is not hers: never the whole account.
            return None
        born = facts.date_of_birth
        if born is None or born > today:
            return _empty(facts, reason="no_birth_date")
        done = await _ticked(session, facts.profile_id)
        # Whether a reminder with an hour will reach a phone, so the page
        # never promises a message nobody will get.
        telegram = await session.scalar(
            sa.select(sa.literal(True)).select_from(TelegramLink)
            .where(TelegramLink.user_id == user_id)) is True
        todo = await reminders.list_today(
            session, profile_id=facts.profile_id, today=today,
            age_months=age_in_months(born, today=today), lang=lang)

    since, corrected = reference_date(born, today, facts.gestational_weeks)
    # Before the day she was due a preterm baby has no corrected age yet: she is
    # read as a newborn, with the list of two months ahead of her.
    months, days = _months_and_days(since, today) if since <= today else (0, 0)
    lived_months, lived_days = _months_and_days(born, today)
    age = {"text": age_text(lived_months, lived_days, lang), "months": lived_months,
           "corrected": (_CORRECTED[lang].format(weeks=facts.gestational_weeks,
                                                 age=age_text(months, days, lang))
                         if corrected else None)}
    if months >= BEYOND_MONTHS:
        # No lists past the ones CDC has here, but what has to be done today
        # does not end at thirty months.
        return {**_empty(facts, reason="beyond"), "age": age, "todo": todo, "telegram": telegram}

    reached, coming = stages(months)
    url_lang = "es" if lang == "es" else "en"
    shown = {m["id"] for stage in (reached, coming) if stage for m in stage["milestones"]}
    # The doses not noted, in the words of Guardar's own card (services/today),
    # so the two screens never count them differently. Its own session.
    today_card = await build_today(user_id=user_id, profile_id=facts.profile_id, locale=locale,
                                   now=now)
    # The count («2 vacunas pendientes»), not the names: the names are on
    # Guardar, where they are noted, and five lines of them hid today's list.
    line = today_card["line"]
    doses = line["text"] if line and line["kind"] == "vaccine" else None
    return {
        "profile_id": str(facts.profile_id),
        "name": facts.display_name,
        "age": age,
        "reason": None,
        "news": news_for(since, today, lang) if since <= today else [],
        "todo": todo,
        "telegram": telegram,
        "vaccines": doses,
        "play": play_for(months, (today - born).days, lang),
        "tip": tip_for(months, (today - born).days, lang),
        "reached": _stage(reached, done, lang, act_early=True) if reached else None,
        "coming": _stage(coming, done, lang, act_early=False) if coming else None,
        "known_before": known_before(done, shown, lang),
        "disclaimer": _NOT_A_TEST[lang],
        "source": {"name": _SOURCE[lang], "url": (reached or coming)["url"][url_lang]},
    }


async def set_milestone(*, user_id: UUID, profile_id: UUID, milestone_id: str, done: bool,
                        locale: str, now: datetime) -> bool | None:
    """Tick or untick one line for one child. None when the child or the line is unknown.

    Ticking writes the note with the sentence as she read it, on today's date
    and with no hour: it says she does it now, not that she started today.
    Ticking twice leaves one note (the unique index of 0032), and unticking
    deletes it: it was a tap by mistake, and a note that says the opposite of
    what she now says is worse than none.
    """
    text = milestone_text(milestone_id, locale)
    if text is None:
        return None
    async with AsyncSessionLocal() as session:
        facts = await get_profile_facts(session, user_id=user_id, profile_id=profile_id)
        if facts.profile_id is None:
            return None
        if done:
            await session.execute(
                pg_insert(Observation)
                .values(user_id=user_id, profile_id=facts.profile_id, kind=KIND, code=milestone_id,
                        text=text, source=SOURCE, timed=False,
                        observed_at=datetime.combine(now.date(), MIDDAY, tzinfo=now.tzinfo))
                .on_conflict_do_nothing(index_elements=["profile_id", "code"],
                                        index_where=sa.text("code IS NOT NULL"))
            )
        else:
            await session.execute(
                sa.delete(Observation)
                .where(Observation.user_id == user_id, Observation.profile_id == facts.profile_id,
                       Observation.kind == KIND, Observation.code == milestone_id)
            )
        await session.commit()
    return done


__all__ = ["BEYOND_MONTHS", "KIND", "SKIPPED_IDEAS", "SOURCE", "age_text", "build_daily",
           "CARE_IDEAS", "catalogue", "known_before", "milestone_text", "news_for", "play_for",
           "reference_date", "set_milestone", "stages", "tip_for", "turns"]
