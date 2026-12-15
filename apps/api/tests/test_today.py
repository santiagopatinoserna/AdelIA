"""`GET /today`: what is due today with this child, read from her own tables.

The vision note of 2026-10-22: a mother wants a plan and to feel accompanied,
which on the home screen means one glance answers "what is due today, what
must I not forget". Three sources, nothing invented: the vaccination
calendar against the child's age and record, the `observations` table, and
the "No olvides" section of the last plan the chat stored. Every read goes
through `Scope`, so two children of one mother never share a line.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from adelia.db import AsyncSessionLocal
from adelia.models import ChatMessage, ChatSession, Profile
from adelia.services.observations import add_observation
from adelia.services.today import build_today

from tests.db_helpers import make_user
from tests.pg_gate import PG_AVAILABLE

pytestmark = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")

NOW = datetime(2026, 10, 27, 16, 10, tzinfo=timezone.utc)


def _dob(months: int) -> date:
    """A date of birth `months` whole months before NOW."""
    year, month = NOW.year, NOW.month - months
    while month <= 0:
        year, month = year - 1, month + 12
    return date(year, month, 1)


async def _child(user_id, name="Nora", *, months: int | None = None, default=True) -> Profile:
    async with AsyncSessionLocal() as session:
        profile = Profile(user_id=user_id, display_name=name, relationship="child",
                          date_of_birth=_dob(months) if months is not None else None,
                          is_default=default)
        session.add(profile)
        await session.commit()
        await session.refresh(profile)
        return profile


async def _observe(user_id, profile_id, value, at, kind="temperature", unit="°C", text=None,
                   timed=True):
    async with AsyncSessionLocal() as session:
        await add_observation(
            session, user_id=user_id, profile_id=profile_id, kind=kind, value=value, unit=unit,
            text=text or f"ha tenido {value}", observed_at=at, source="agent", timed=timed,
        )
        await session.commit()


async def _store_plan(user_id, content, *, days_ago=0, profile_id=None):
    async with AsyncSessionLocal() as session:
        chat = ChatSession(user_id=user_id, title="t", profile_id=profile_id)
        session.add(chat)
        await session.flush()
        msg = ChatMessage(session_id=chat.id, user_id=user_id, role="assistant", content=content,
                          created_at=NOW - timedelta(days=days_ago))
        session.add(msg)
        await session.commit()


def _kinds(payload: dict) -> list[str]:
    return [item["kind"] for item in payload["items"]]


async def test_nothing_due_means_no_items():
    """A 6-month-old with every dose noted, no reading this week, no plan: nothing to show."""
    user_id = await make_user()
    child = await _child(user_id, months=6)
    async with AsyncSessionLocal() as session:
        for name in ("Hexavalente", "Hexavalente", "Neumococo", "Neumococo",
                     "Meningococo B", "Meningococo B", "Meningococo C"):
            await add_observation(
                session, user_id=user_id, profile_id=child.id, kind="vaccine", value=None,
                unit=None, text=f"le han puesto la {name}", observed_at=NOW - timedelta(days=30),
                source="agent",
            )
        await session.commit()
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert payload == {"profile_id": str(child.id), "name": "Nora", "line": None, "items": []}


async def test_a_dose_due_this_month_is_named_without_a_dose_amount():
    """At 3 months with the 2-month doses noted, the 4-month ones are within a month."""
    user_id = await make_user()
    child = await _child(user_id, months=3)
    for name in ("Hexavalente", "Neumococo", "Meningococo B", "Rotavirus"):
        await _observe(user_id, child.id, None, NOW - timedelta(days=30), kind="vaccine",
                       unit=None, text=f"le han puesto la {name}")
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    vaccine = [i for i in payload["items"] if i["kind"] == "vaccine"]
    assert len(vaccine) == 1
    text = vaccine[0]["text"]
    assert "Hexavalente" in text and "4 meses" in text and "2.ª dosis" in text
    assert "Meningococo C" in text
    assert vaccine[0]["tone"] == "neutral"
    assert "mg" not in text and "ml" not in text


async def test_doses_further_than_a_month_away_do_not_show():
    """At 9 months with the 2 and 4 month doses noted, the 11-month ones are not for today."""
    user_id = await make_user()
    child = await _child(user_id, months=9)
    for name in ("Hexavalente", "Hexavalente", "Neumococo", "Neumococo",
                 "Meningococo B", "Meningococo B", "Meningococo C"):
        await _observe(user_id, child.id, None, NOW - timedelta(days=60), kind="vaccine",
                       unit=None, text=f"le han puesto la {name}")
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert _kinds(payload) == []
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es",
                                now=NOW.replace(month=12))
    assert _kinds(payload) == ["vaccine"]
    assert payload["items"][0]["tone"] == "neutral"


async def test_overdue_doses_are_a_warning_and_a_siblings_record_does_not_cover_them():
    user_id = await make_user()
    nora = await _child(user_id, "Nora", months=6)
    adel = await _child(user_id, "Adel", months=30, default=False)
    for name in ("Hexavalente", "Hexavalente", "Neumococo", "Neumococo",
                 "Meningococo B", "Meningococo B", "Meningococo C"):
        await _observe(user_id, adel.id, None, NOW - timedelta(days=60), kind="vaccine",
                       unit=None, text=f"le han puesto la {name}")
    payload = await build_today(user_id=user_id, profile_id=nora.id, locale="es", now=NOW)
    assert _kinds(payload) == ["vaccine"]
    assert payload["items"][0]["tone"] == "warn"
    assert "Hexavalente" in payload["items"][0]["text"]


async def test_with_two_children_a_row_of_no_child_is_neither_ones():
    """Question 33: a vaccine noted under nobody ticked both siblings' calendars, and
    a temperature under nobody was today's reading of both."""
    user_id = await make_user()
    nora = await _child(user_id, "Nora", months=9)
    for name in ("Hexavalente", "Hexavalente", "Neumococo", "Neumococo",
                 "Meningococo B", "Meningococo B", "Meningococo C"):
        await _observe(user_id, None, None, NOW - timedelta(days=90), kind="vaccine",
                       unit=None, text=f"le han puesto la {name}")
    await _observe(user_id, None, 38.4, NOW - timedelta(hours=2))

    async def today():
        return await build_today(user_id=user_id, profile_id=nora.id, locale="es", now=NOW)

    assert _kinds(await today()) == ["observation"]
    await _child(user_id, "Adel", months=30, default=False)
    payload = await today()
    assert _kinds(payload) == ["vaccine"]
    assert "Hexavalente" in payload["items"][0]["text"]


# The one line of Guardar (2026-12-15): what is pending, counted, with a link to
# the detail. The whole card put eight lines of vaccine names above the field.
@pytest.mark.parametrize(("locale", "pending", "one", "soon"), [
    ("es", "7 vacunas pendientes", "1 vacuna pendiente", "1 vacuna dentro de poco"),
    ("en", "7 vaccines pending", "1 vaccine pending", "1 vaccine due soon"),
])
async def test_the_line_counts_the_doses_the_detail_names(locale, pending, one, soon):
    user_id = await make_user()
    child = await _child(user_id, months=7)

    async def today(at=NOW):
        return await build_today(user_id=user_id, profile_id=child.id, locale=locale, now=at)

    async def noted(*names):
        for name in names:
            await _observe(user_id, child.id, None, NOW - timedelta(days=30), kind="vaccine",
                           unit=None, text=f"le han puesto la {name}")

    payload = await today()
    assert payload["profile_id"] == str(child.id)
    assert payload["line"] == {"kind": "vaccine", "text": pending, "tone": "warn"}
    # The names stay whole in the detail, and there are as many as the line says.
    names = payload["items"][0]["text"]
    assert "Hexavalente" in names and names.count("dosis") == 7

    await noted("Hexavalente", "Hexavalente", "Neumococo", "Neumococo",
                "Meningococo B", "Meningococo B")
    assert (await today())["line"] == {"kind": "vaccine", "text": one, "tone": "warn"}
    await noted("Meningococo C")
    assert (await today())["line"] is None
    # Three months later the next ones are within a month: announced, not a warning.
    later = NOW.replace(year=2027, month=1)
    due = await today(later)
    n = due["items"][0]["text"].count("dosis")
    assert due["line"]["tone"] == "neutral"
    assert due["line"]["text"] == (soon if n == 1 else soon.replace("1 vacuna", f"{n} vacunas")
                                   .replace("1 vaccine", f"{n} vaccines"))


def test_the_count_reads_in_french():
    """fr reads the French calendar, so the words are checked on given doses."""
    from adelia.agent.pediatrics import VaccineStatus
    from adelia.services.today import _vaccine_count

    def doses(n, status):
        return [VaccineStatus(name=f"dose {i}", due_month=2, dose=1, status=status)
                for i in range(n)]

    assert _vaccine_count(doses(1, "overdue"), 3, "fr") == "1 vaccin en attente"
    assert _vaccine_count(doses(2, "overdue"), 3, "fr") == "2 vaccins en attente"
    assert _vaccine_count(doses(1, "due"), 2, "fr") == "1 vaccin bientôt à faire"
    assert _vaccine_count(doses(2, "due"), 2, "fr") == "2 vaccins bientôt à faire"
    # With one late and one to come, the late one alone, as in the detail.
    assert _vaccine_count(doses(1, "overdue") + doses(2, "due"), 2, "fr") == "1 vaccin en attente"


async def test_the_line_is_the_vaccines_then_her_plan_then_the_last_reading():
    """Pending first. A reading is not something to do: it has the line only
    when nothing is pending, and the detail always has all three."""
    user_id = await make_user()
    late = await _child(user_id, months=7)
    await _observe(user_id, late.id, 37.8, NOW - timedelta(hours=2))
    await _store_plan(user_id, PLAN, days_ago=1, profile_id=late.id)
    payload = await build_today(user_id=user_id, profile_id=late.id, locale="es", now=NOW)
    assert _kinds(payload) == ["vaccine", "observation", "remember"]
    assert payload["line"]["text"] == "7 vacunas pendientes"

    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    await _observe(user_id, child.id, 37.8, NOW - timedelta(hours=2))
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert payload["line"] == payload["items"][0]
    assert payload["line"]["text"] == "Temperatura: hoy 37,8 °C."
    await _store_plan(user_id, PLAN, days_ago=1, profile_id=child.id)
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert payload["line"]["text"] == "Apunta cada toma y cada pañal mojado hasta mañana."
    assert _kinds(payload) == ["observation", "remember"]


async def test_no_date_of_birth_means_no_vaccine_line():
    user_id = await make_user()
    child = await _child(user_id)
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert _kinds(payload) == []


async def _well_vaccinated_child(user_id, name="Nora", *, default=True) -> Profile:
    """A 9-month-old with every dose to date noted, so only observations and plans show."""
    child = await _child(user_id, name, months=9, default=default)
    for vac in ("Hexavalente", "Hexavalente", "Neumococo", "Neumococo",
                "Meningococo B", "Meningococo B", "Meningococo C"):
        await _observe(user_id, child.id, None, NOW - timedelta(days=90), kind="vaccine",
                       unit=None, text=f"le han puesto la {vac}")
    return child


async def test_todays_reading_is_compared_with_yesterdays():
    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    await _observe(user_id, child.id, 37.2, NOW - timedelta(days=1))
    await _observe(user_id, child.id, 37.8, NOW - timedelta(hours=2))
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert _kinds(payload) == ["observation"]
    assert payload["items"][0]["text"] == "Temperatura: ayer 37,2 °C, hoy 37,8 °C."
    assert payload["items"][0]["tone"] == "neutral"


async def test_a_first_reading_stands_alone_and_an_old_one_does_not_show():
    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    await _observe(user_id, child.id, 37.2, NOW - timedelta(days=3))
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert _kinds(payload) == []
    await _observe(user_id, child.id, 150, NOW - timedelta(days=1), kind="feed", unit="ml")
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert payload["items"][0]["text"] == "Toma: ayer 150 ml."


async def test_a_reading_from_another_year_says_its_year():
    """Since the record goes back to birth (agent/record, 2026-11-24) the reading
    before today's weight can be the one at birth, a year ago. The card printed
    «el 10/11 3,2 kg, hoy 9,8 kg»: last month's weight, to anyone reading it. The
    record's own reply already said «el 10/11/25»; the card now uses its words."""
    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    born = datetime(2025, 11, 10, 12, 0, tzinfo=timezone.utc)
    await _observe(user_id, child.id, 3.2, born, kind="weight", unit="kg", timed=False)
    await _observe(user_id, child.id, 9.8, NOW - timedelta(hours=2), kind="weight", unit="kg")
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert payload["items"][0]["text"] == "Peso: el 10/11/25 3,2 kg, hoy 9,8 kg."
    en = await build_today(user_id=user_id, profile_id=child.id, locale="en", now=NOW)
    assert en["items"][0]["text"] == "Weight: on 10/11/25 3.2 kg, today 9.8 kg."
    # This year's readings keep the short date.
    await _observe(user_id, child.id, 9.9, NOW - timedelta(hours=1), kind="weight", unit="kg")
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert payload["items"][0]["text"] == "Peso: hoy a las 14:10 9,8 kg, hoy a las 15:10 9,9 kg."


async def test_a_siblings_reading_never_appears_under_this_child():
    user_id = await make_user()
    nora = await _well_vaccinated_child(user_id, "Nora")
    adel = await _well_vaccinated_child(user_id, "Adel", default=False)
    await _observe(user_id, adel.id, 38.5, NOW - timedelta(hours=1))
    await _observe(user_id, nora.id, 37.0, NOW - timedelta(days=1))
    payload = await build_today(user_id=user_id, profile_id=nora.id, locale="es", now=NOW)
    assert payload["name"] == "Nora"
    assert [i["text"] for i in payload["items"]] == ["Temperatura: ayer 37 °C."]


async def test_the_reading_speaks_her_language():
    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    await _observe(user_id, child.id, 37.2, NOW - timedelta(days=1))
    await _observe(user_id, child.id, 37.8, NOW - timedelta(hours=2))
    en = await build_today(user_id=user_id, profile_id=child.id, locale="en", now=NOW)
    fr = await build_today(user_id=user_id, profile_id=child.id, locale="fr", now=NOW)
    # fr reads the French calendar (pediatrics: a locale is the only country signal
    # until Profile carries one), so pick the reading by kind, not by position.
    reading = {lang: next(i for i in p["items"] if i["kind"] == "observation")
               for lang, p in (("en", en), ("fr", fr))}
    assert reading["en"]["text"] == "Temperature: yesterday 37.2 °C, today 37.8 °C."
    # French keeps the no-break space before the unit, as record.py already does.
    assert reading["fr"]["text"] == "Température : hier 37,2\u00a0°C, aujourd’hui 37,8\u00a0°C."


PLAN = (
    "## Hoy\n- Ofrécele pecho o biberón más a menudo [ev_1].\n\n"
    "## Vigila\n- Que moje al menos 4 pañales.\n\n"
    "## Cuándo ir al médico\n- Si la fiebre pasa de 38 °C.\n\n"
    "## No olvides\n- Apunta cada toma y cada pañal mojado hasta mañana [ev_2].\n"
    "- Lleva la cartilla a la revisión.\n"
)


async def test_the_last_plans_no_olvides_line_is_shown_without_citation_markers():
    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    await _store_plan(user_id, PLAN, days_ago=2)
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert _kinds(payload) == ["remember"]
    assert payload["items"][0]["text"] == "Apunta cada toma y cada pañal mojado hasta mañana."


async def test_a_plan_older_than_a_week_or_without_the_section_is_skipped():
    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    await _store_plan(user_id, PLAN, days_ago=8)
    await _store_plan(user_id, "Una respuesta corta sin apartados [ev_1].", days_ago=1)
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="es", now=NOW)
    assert _kinds(payload) == []


async def test_with_two_children_the_plan_line_cannot_be_attributed_and_is_skipped():
    """chat_messages carry no profile_id: a plan about Adel must not land under Nora."""
    user_id = await make_user()
    nora = await _well_vaccinated_child(user_id, "Nora")
    await _well_vaccinated_child(user_id, "Adel", default=False)
    await _store_plan(user_id, PLAN, days_ago=1)
    payload = await build_today(user_id=user_id, profile_id=nora.id, locale="es", now=NOW)
    assert _kinds(payload) == []


ADEL_PLAN = (
    "## Hoy\n- Dale agua a sorbos [ev_1].\n\n"
    "## No olvides\n- Lleva el termómetro a la guardería [ev_3].\n"
)


async def test_two_siblings_each_see_only_their_own_plan_line():
    """The session carries the child it was about: Adel's newer plan stays under Adel."""
    user_id = await make_user()
    nora = await _well_vaccinated_child(user_id, "Nora")
    adel = await _well_vaccinated_child(user_id, "Adel", default=False)
    await _store_plan(user_id, PLAN, days_ago=2, profile_id=nora.id)
    await _store_plan(user_id, ADEL_PLAN, days_ago=1, profile_id=adel.id)
    for_nora = await build_today(user_id=user_id, profile_id=nora.id, locale="es", now=NOW)
    for_adel = await build_today(user_id=user_id, profile_id=adel.id, locale="es", now=NOW)
    assert [i["text"] for i in for_nora["items"]] == [
        "Apunta cada toma y cada pañal mojado hasta mañana."
    ]
    assert [i["text"] for i in for_adel["items"]] == ["Lleva el termómetro a la guardería."]


async def test_with_two_children_an_untagged_plan_never_wins_over_her_own():
    """A session from before profile_id existed cannot be attributed with two children."""
    user_id = await make_user()
    nora = await _well_vaccinated_child(user_id, "Nora")
    await _well_vaccinated_child(user_id, "Adel", default=False)
    await _store_plan(user_id, PLAN, days_ago=3, profile_id=nora.id)
    await _store_plan(user_id, ADEL_PLAN, days_ago=1)
    payload = await build_today(user_id=user_id, profile_id=nora.id, locale="es", now=NOW)
    assert [i["text"] for i in payload["items"]] == [
        "Apunta cada toma y cada pañal mojado hasta mañana."
    ]


async def test_with_one_child_the_default_profile_reads_her_tagged_and_untagged_plans():
    """No profile_id in the request resolves to the default child, as the home page asks."""
    user_id = await make_user()
    nora = await _well_vaccinated_child(user_id, "Nora")
    await _store_plan(user_id, PLAN, days_ago=3)
    payload = await build_today(user_id=user_id, profile_id=None, locale="es", now=NOW)
    assert _kinds(payload) == ["remember"]
    await _store_plan(user_id, ADEL_PLAN, days_ago=1, profile_id=nora.id)
    payload = await build_today(user_id=user_id, profile_id=None, locale="es", now=NOW)
    assert [i["text"] for i in payload["items"]] == ["Lleva el termómetro a la guardería."]


async def test_a_conversation_she_deleted_leaves_the_card():
    user_id = await make_user()
    nora = await _well_vaccinated_child(user_id, "Nora")
    await _store_plan(user_id, PLAN, days_ago=1, profile_id=nora.id)
    async with AsyncSessionLocal() as session:
        chat = await session.scalar(sa.select(ChatSession).where(ChatSession.user_id == user_id))
        chat.deleted_at = NOW
        await session.commit()
    payload = await build_today(user_id=user_id, profile_id=nora.id, locale="es", now=NOW)
    assert _kinds(payload) == []


async def test_the_section_is_read_in_her_language():
    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    await _store_plan(user_id, "## Today\n- Rest.\n\n## Don’t forget\n- Bring the card [ev_1].\n")
    payload = await build_today(user_id=user_id, profile_id=child.id, locale="en", now=NOW)
    remember = next(i for i in payload["items"] if i["kind"] == "remember")
    assert remember["text"] == "Bring the card."


async def test_another_mothers_profile_id_yields_nothing():
    """The id of a child that is not hers resolves to no profile, never to her whole record."""
    user_id = await make_user()
    other = await make_user()
    mine = await _well_vaccinated_child(user_id)
    hers = await _well_vaccinated_child(other)
    await _observe(user_id, mine.id, 37.8, NOW - timedelta(hours=2))
    await _observe(other, hers.id, 39.0, NOW - timedelta(hours=1))
    payload = await build_today(user_id=user_id, profile_id=hers.id, locale="es", now=NOW)
    assert payload == {"profile_id": None, "name": None, "line": None, "items": []}


class _ClockAtNow(datetime):
    """The router's `datetime.now(LOCAL_TZ)`, frozen at NOW.

    `_well_vaccinated_child` is 9 months old at NOW. Against the real clock the
    test passed until 2026-11-01, when she turned 10 and the 11-month doses
    came due within the card's one-month window: the date of birth was pinned
    to NOW, the endpoint's clock was not.
    """

    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


async def test_the_endpoint_answers_for_the_signed_in_mother_only(client, monkeypatch):
    from adelia.auth import get_current_user_id
    from adelia.main import app

    monkeypatch.setattr("adelia.routers.today.datetime", _ClockAtNow)
    user_id = await make_user()
    child = await _well_vaccinated_child(user_id)
    await _observe(user_id, child.id, 37.8, NOW - timedelta(hours=1))
    unauthenticated = await client.get("/today")
    assert unauthenticated.status_code == 401

    async def fake_user_id():
        return user_id

    app.dependency_overrides[get_current_user_id] = fake_user_id
    try:
        res = await client.get("/today", params={"locale": "es"})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 200
    body = res.json()
    assert body["name"] == "Nora"
    assert [i["kind"] for i in body["items"]] == ["observation"]
    # With the clock pinned the day word is known: the reading an hour before
    # NOW is 16:10 in Madrid, the same day.
    assert body["items"][0]["text"] == "Temperatura: hoy 37,8 °C."


def test_vaccines_due_the_same_month_are_grouped_once():
    """Three doses of the same visit read as one line, not three repetitions of
    'a los 2 meses': the card is scanned by a mother, not parsed by a script."""
    from adelia.agent.pediatrics import VaccineStatus
    from adelia.services.today import _vaccine_item
    statuses = [
        VaccineStatus(name="Hexavalente DTPa-VPI-Hib-HB, 1.ª dosis", due_month=2, dose=1,
                      status="overdue"),
        VaccineStatus(name="Neumococo conjugada, 1.ª dosis", due_month=2, dose=1, status="overdue"),
        VaccineStatus(name="Meningococo B, 1.ª dosis", due_month=2, dose=1, status="overdue"),
    ]
    item = _vaccine_item(statuses, age_months=3, lang="es")
    text = item["text"]
    assert text.count("a los 2 meses") == 1
    assert " · " in text
    # The same words in pieces, for the list by visit the page draws.
    assert item["lead"] == "Sin anotar y ya tocaba" and text.startswith(item["lead"] + ": ")
    assert item["close"] == "Si está puesta, dímelo y lo apunto."
    assert text.endswith(item["close"])
    assert item["visits"] == [{"at": "a los 2 meses", "names": [s.name for s in statuses]}]


def test_the_vaccine_sentence_keeps_its_words_in_the_three_languages():
    from adelia.agent.pediatrics import VaccineStatus
    from adelia.services.today import _vaccine_item

    def text(status, lang):
        return _vaccine_item([VaccineStatus(name="MenB", due_month=2, dose=1, status=status)],
                             age_months=2, lang=lang)["text"]

    assert text("due", "es") == "Le toca pronto: MenB (a los 2 meses)."
    assert text("due", "en") == "Due soon: MenB (at 2 months)."
    assert text("due", "fr") == "Bientôt à faire : MenB (à 2 mois)."
    assert text("overdue", "en") == ("Not noted and already due: MenB (at 2 months). "
                                     "If it was given, tell me and I will note it.")
    assert text("overdue", "fr") == ("Pas notée et déjà due : MenB (à 2 mois). "
                                     "Si elle est faite, dites-le-moi et je la note.")
