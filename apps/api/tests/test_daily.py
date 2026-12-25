"""Día a día (services/daily, routers/daily): her child's lists, one idea, her ticks.

docs/specs/DIA_A_DIA.md. Everything here is picked by code: which list a child
of this age has reached and which comes next, the idea of the day, and what a
tick writes. These pin the promises of the module's docstring: no verdict, one
child at a time, a tick is a note like any other, and a mother whose
subscription lapsed can still open the page.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa

from adelia.agent import record
from adelia.agent.graph import LOCAL_TZ
from adelia.config import settings
from adelia.db import AsyncSessionLocal
from adelia.models import OBSERVATION_KINDS, Observation, Profile
from adelia.services import daily

from tests.db_helpers import make_user
from tests.pg_gate import PG_AVAILABLE
from tests.test_auth import make_token

NOW = datetime(2026, 12, 21, 9, 30, tzinfo=LOCAL_TZ)
TODAY = NOW.date()


# --- no database ----------------------------------------------------------------------

@pytest.mark.parametrize("months,reached,coming", [
    (0, None, 2), (1, None, 2), (2, 2, 4), (5, 4, 6), (8, 6, 9), (13, 12, 15),
    (23, 18, 24), (24, 24, None), (29, 24, None),
])
def test_the_list_she_has_reached_and_the_next_one(months, reached, coming):
    got = daily.stages(months)

    assert tuple(a["months"] if a else None for a in got) == (reached, coming)


@pytest.mark.parametrize("months,days,lang,text", [
    (0, 12, "es", "12 días"), (0, 1, "es", "1 día"), (4, 12, "es", "4 meses y 12 días"),
    (1, 0, "es", "1 mes"), (25, 3, "es", "2 años y 1 mes"), (24, 9, "es", "2 años"),
    (4, 12, "en", "4 months and 12 days"), (4, 1, "fr", "4 mois et 1 jour"),
])
def test_her_age_in_two_units_at_most(months, days, lang, text):
    assert daily.age_text(months, days, lang) == text


def test_a_preterm_baby_is_read_from_the_day_she_was_due_until_she_is_two():
    born = date(2026, 6, 1)

    assert daily.reference_date(born, TODAY, 32) == (born + timedelta(days=56), True)
    # At term, with no weeks given, and from her second birthday: her birthday.
    assert daily.reference_date(born, TODAY, 39) == (born, False)
    assert daily.reference_date(born, TODAY, None) == (born, False)
    assert daily.reference_date(date(2024, 12, 1), TODAY, 30) == (date(2024, 12, 1), False)


def test_the_game_is_the_same_all_day_and_another_one_tomorrow():
    today, tomorrow = daily.play_for(4, 133, "es"), daily.play_for(4, 134, "es")

    assert today == daily.play_for(4, 133, "es")
    assert today[0]["id"] != tomorrow[0]["id"]
    # «Otro juego» goes through every game of the age once, today's first.
    assert today[1:] + today[:1] == tomorrow
    assert len({g["id"] for g in today}) == len(today) == 14
    assert all(g["id"].startswith("4.tip") and g["text"] for g in today)
    # Before two months: the games of the first page CDC has.
    assert daily.play_for(0, 10, "es")[0]["id"].startswith("2.tip")


def test_a_game_is_something_to_do_with_the_child_and_advice_is_the_rest():
    games = {g["id"] for g in daily.play_for(4, 0, "en")}
    # Peekaboo and a toy to follow are games; what to feed and screens are not.
    assert {"4.tip13", "4.tip10"} <= games
    assert not games & {"4.tip06", "4.tip05", "4.tip09"}
    assert daily.tip_for(4, 0, "en")["id"] in daily.CARE_IDEAS
    assert daily.tip_for(4, 0, "en") != daily.tip_for(4, 1, "en")
    # Every age has both, and every idea CDC gives is one or the other.
    for age in daily.catalogue():
        ids = {t["id"] for t in age["tips"]}
        assert len(ids - daily.CARE_IDEAS) >= 8 and len(ids & daily.CARE_IDEAS) >= 5
    assert daily.CARE_IDEAS <= {t["id"] for a in daily.catalogue() for t in a["tips"]}
    assert daily.SKIPPED_IDEAS <= daily.CARE_IDEAS


def test_no_day_of_her_first_thirty_months_shows_a_skipped_idea():
    for day in range(0, 915):
        months = int(day / 30.4375)
        shown = {daily.tip_for(months, day, "en")["id"],
                 *(g["id"] for g in daily.play_for(months, day, "en"))}
        assert not shown & daily.SKIPPED_IDEAS


def test_what_was_ticked_on_a_list_now_behind_is_still_what_the_child_knows():
    done = {"4.holds_toy", "2.looksface", "9.is_shy"}

    before = daily.known_before(done, shown={"9.is_shy"}, lang="es")

    assert [m["id"] for m in before] == ["2.looksface", "4.holds_toy"]
    assert before[0]["text"] == "Te mira a la cara" and before[0]["done"] is True


@pytest.mark.parametrize("since,lang,lines", [
    # The day she turns 4 months: the month, the list it brings, and the next.
    (date(2026, 8, 21), "es", ["Hoy cumple 4 meses.",
                               "Desde hoy tiene lista nueva: la de los 4 meses.",
                               "Faltan 62 días para la lista de los 6 meses."]),
    # 5 months today: a month with no list of its own.
    (date(2026, 7, 21), "es", ["Hoy cumple 5 meses.",
                               "Faltan 31 días para la lista de los 6 meses."]),
    (date(2026, 6, 22), "es", ["Mañana llega la lista de los 6 meses."]),
    # A newborn, and a child past the last list.
    (date(2026, 12, 9), "es", ["Faltan 50 días para la lista de los 2 meses."]),
    (date(2024, 11, 3), "es", []),
    (date(2026, 7, 21), "en", ["5 months old today.", "31 days until the list for 6 months."]),
    (date(2026, 7, 21), "fr", ["5 mois aujourd’hui.",
                               "Encore 31 jours avant la liste des 6 mois."]),
])
def test_what_is_new_today_is_a_matter_of_dates(since, lang, lines):
    assert daily.news_for(since, TODAY, lang) == lines


def test_a_month_turns_on_the_last_day_of_a_shorter_month():
    assert daily.turns(date(2026, 8, 31), 1) == date(2026, 9, 30)
    assert daily.turns(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert daily.turns(date(2026, 8, 9), 4) == date(2026, 12, 9)


def test_a_line_she_writes_never_becomes_a_milestone():
    """`milestone` is a kind of note and not one the field can produce: the
    prompt the model reads is the one it was measured with."""
    assert "milestone" in OBSERVATION_KINDS
    assert "milestone" not in record.WRITTEN_KINDS
    assert set(record.WRITTEN_KINDS) == set(OBSERVATION_KINDS) - {"milestone"}
    assert record.validate_args(
        {"kind": "milestone", "value": None, "unit": None, "text": "ya gatea",
         "observed_at": NOW.isoformat()}, now=NOW) is None
    for lang in ("es", "en", "fr"):
        assert record._KIND_LABEL[lang]["milestone"]


# --- with the database ----------------------------------------------------------------

db = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")


@pytest.fixture(autouse=True)
def _signed_and_selling(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret", "test-secret")
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_gate")


async def _child(user_id, name="Nora", *, born: date | None = date(2026, 8, 9),
                 weeks: int | None = None, default=True) -> Profile:
    async with AsyncSessionLocal() as session:
        profile = Profile(user_id=user_id, display_name=name, relationship="child",
                          date_of_birth=born, gestational_weeks=weeks, is_default=default)
        session.add(profile)
        await session.commit()
        await session.refresh(profile)
        return profile


async def _page(user_id, profile_id=None, locale="es"):
    return await daily.build_daily(user_id=user_id, profile_id=profile_id, locale=locale, now=NOW)


async def _tick(user_id, profile_id, milestone_id, done=True, locale="es"):
    return await daily.set_milestone(user_id=user_id, profile_id=profile_id,
                                     milestone_id=milestone_id, done=done, locale=locale, now=NOW)


async def _notes(profile_id) -> list[Observation]:
    async with AsyncSessionLocal() as session:
        return list(await session.scalars(
            sa.select(Observation).where(Observation.profile_id == profile_id)))


def _auth(user_id) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(str(user_id))}"}


@db
async def test_a_child_of_four_months_and_twelve_days():
    user_id = await make_user()
    nora = await _child(user_id)  # born 2026-08-09

    page = await _page(user_id)

    assert (page["name"], page["profile_id"], page["reason"]) == ("Nora", str(nora.id), None)
    assert page["age"] == {"text": "4 meses y 12 días", "months": 4, "corrected": None}
    assert (page["reached"]["months"], page["reached"]["at"]) == (4, "a los 4 meses")
    assert (page["coming"]["months"], page["coming"]["at"]) == (6, "a los 6 meses")
    assert len(page["reached"]["items"]) == 13 and len(page["coming"]["items"]) == 12
    first = page["reached"]["items"][0]
    assert first == {"id": "4.smiles_attention", "area": "social", "done": False,
                     "text": "Sonríe él solo para llamar tu atención"}
    assert page["play"][0]["id"].startswith("4.tip") and page["tip"]["id"] in daily.CARE_IDEAS
    assert page["todo"] == [] and page["known_before"] == []
    # 4 months and 12 days: nothing turned today, and the list of 6 is 50 days off.
    assert page["news"] == ["Faltan 50 días para la lista de los 6 meses."]
    # CDC's own sentence under the list she has reached, and never under the
    # one that is still ahead of her.
    assert "pediatra" in page["reached"]["note"] and "sin esperar" in page["reached"]["note"]
    assert page["coming"]["note"] is None
    assert "No son una prueba" in page["disclaimer"]
    assert page["source"]["url"] == "https://www.cdc.gov/act-early/es/milestones/4-months.html"
    # The Spanish is AdelIA's adaptation of CDC's, and the page says so.
    assert page["source"]["name"].endswith("adaptado por AdelIA")


@db
async def test_a_tick_is_a_note_of_today_and_two_taps_leave_one():
    user_id = await make_user()
    nora = await _child(user_id)

    assert await _tick(user_id, nora.id, "4.smiles_attention") is True
    assert await _tick(user_id, nora.id, "4.smiles_attention") is True

    (note,) = await _notes(nora.id)
    assert (note.kind, note.source, note.code) == ("milestone", "daily", "4.smiles_attention")
    assert note.text == "Sonríe él solo para llamar tu atención"
    assert (note.value, note.unit, note.timed) == (None, None, False)
    assert note.observed_at.astimezone(LOCAL_TZ).date() == TODAY
    page = await _page(user_id)
    assert [i["done"] for i in page["reached"]["items"]][:2] == [True, False]


@db
async def test_unticking_removes_the_note():
    user_id = await make_user()
    nora = await _child(user_id)
    await _tick(user_id, nora.id, "4.holds_toy")

    assert await _tick(user_id, nora.id, "4.holds_toy", done=False) is False

    assert await _notes(nora.id) == []
    # And unticking what was never ticked is not an error.
    assert await _tick(user_id, nora.id, "4.holds_toy", done=False) is False


@db
async def test_the_sentence_about_her_pediatrician_comes_with_the_list_whatever_is_ticked():
    """The page shows it while a line is unticked (e2e/dia-a-dia.spec.ts). It
    comes even with every line ticked, so unticking one brings it back without
    another request."""
    user_id = await make_user()
    nora = await _child(user_id)
    for item in (await _page(user_id))["reached"]["items"]:
        await _tick(user_id, nora.id, item["id"])

    page = await _page(user_id)

    assert all(i["done"] for i in page["reached"]["items"])
    assert "pediatra" in page["reached"]["note"] and page["coming"]["note"] is None


@db
async def test_one_child_never_shows_her_sisters_ticks():
    user_id = await make_user()
    nora = await _child(user_id)
    adel = await _child(user_id, "Adel", default=False)
    await _tick(user_id, nora.id, "4.smiles_attention")

    page = await _page(user_id, adel.id)

    assert page["name"] == "Adel"
    assert not any(i["done"] for i in page["reached"]["items"])
    # The same line for him is a second note, not a conflict with hers.
    assert await _tick(user_id, adel.id, "4.smiles_attention") is True
    assert len(await _notes(adel.id)) == 1 and len(await _notes(nora.id)) == 1


@db
async def test_another_mothers_child_is_not_found():
    user_id, other = await make_user(), await make_user()
    theirs = await _child(other)

    assert await _page(user_id, theirs.id) is None
    assert await _tick(user_id, theirs.id, "4.smiles_attention") is None
    assert await _notes(theirs.id) == []


@db
async def test_a_line_that_is_not_on_any_list_is_refused():
    user_id = await make_user()
    nora = await _child(user_id)

    assert await _tick(user_id, nora.id, "4.walks_on_the_moon") is None
    assert await _notes(nora.id) == []


@db
async def test_without_a_birth_date_the_page_says_so_and_shows_no_list():
    user_id = await make_user()
    await _child(user_id, born=None)

    page = await _page(user_id)

    assert (page["reason"], page["age"], page["reached"], page["coming"], page["play"]) == (
        "no_birth_date", None, None, None, [])


@db
async def test_past_the_lists_it_holds_it_shows_none():
    user_id = await make_user()
    await _child(user_id, born=date(2023, 3, 1))

    page = await _page(user_id)

    assert page["reason"] == "beyond" and page["age"]["text"] == "3 años y 9 meses"
    assert (page["reached"], page["coming"], page["play"], page["tip"]) == (None, None, [], None)


@db
async def test_a_newborn_sees_what_comes_at_two_months_and_nothing_to_tick_behind_her():
    user_id = await make_user()
    await _child(user_id, born=TODAY - timedelta(days=12))

    page = await _page(user_id)

    assert page["age"]["text"] == "12 días"
    assert page["reached"] is None and page["coming"]["months"] == 2
    assert page["play"][0]["id"].startswith("2.tip")


@db
async def test_a_baby_born_at_32_weeks_is_read_at_her_corrected_age_and_told_so():
    user_id = await make_user()
    await _child(user_id, born=date(2026, 6, 21), weeks=32)  # 6 months by the calendar

    page = await _page(user_id)

    # Due on 2026-08-16: four months and five days ago.
    assert page["age"]["text"] == "6 meses"
    assert page["age"]["corrected"] == (
        "Nació en la semana 32: las listas se leen a su edad corregida, 4 meses y 5 días.")
    assert (page["reached"]["months"], page["coming"]["months"]) == (4, 6)


@db
async def test_in_french_the_lists_are_adelias_translation_and_the_page_says_so():
    user_id = await make_user()
    nora = await _child(user_id)
    await _tick(user_id, nora.id, "4.turns_head", locale="fr")

    page = await _page(user_id, locale="fr")

    assert page["reached"]["items"][5]["text"] == "Tourne la tête vers le son de ta voix"
    assert "traduit par AdelIA" in page["source"]["name"]
    assert page["source"]["url"].endswith("/act-early/milestones/4-months.html")
    assert (await _notes(nora.id))[0].text == "Tourne la tête vers le son de ta voix"


# --- the routes -----------------------------------------------------------------------

@db
async def test_the_page_over_http_and_a_tick_that_shows_in_historial(client):
    user_id = await make_user()
    nora = await _child(user_id, born=datetime.now(LOCAL_TZ).date() - timedelta(days=130))

    page = (await client.get("/daily", params={"locale": "es"}, headers=_auth(user_id))).json()
    assert page["reached"]["months"] == 4
    res = await client.post("/daily/milestones", headers=_auth(user_id), json={
        "profile_id": str(nora.id), "id": "4.brings_hands", "done": True, "locale": "es"})

    assert res.status_code == 200 and res.json() == {"id": "4.brings_hands", "done": True}
    history = (await client.get("/history", params={"locale": "es"},
                                headers=_auth(user_id))).json()
    (day,) = history["days"]
    assert [(n["kind"], n["time"], n["text"]) for n in day["notes"]] == [
        ("milestone", None, "Ya lo hace: Se lleva las manos a la boca")]


@db
async def test_what_she_ticked_leaves_with_her_export_under_its_id(client):
    user_id = await make_user()
    nora = await _child(user_id)
    await _tick(user_id, nora.id, "4.holds_toy")

    payload = (await client.get("/users/me/export", headers=_auth(user_id))).json()

    (note,) = payload["adelia"]["observations"]
    assert (note["kind"], note["code"], note["source"], note["profile_id"]) == (
        "milestone", "4.holds_toy", "daily", str(nora.id))
    assert note["text"] == "Sujeta un juguete cuando se lo pones en la mano"


@db
async def test_the_routes_answer_404_for_a_child_or_a_line_that_is_not_hers(client):
    user_id, other = await make_user(), await make_user()
    nora = await _child(user_id)
    theirs = await _child(other)

    assert (await client.get("/daily", params={"profile_id": str(theirs.id)},
                             headers=_auth(user_id))).status_code == 404
    assert (await client.get("/daily", params={"profile_id": str(uuid4())},
                             headers=_auth(user_id))).status_code == 404
    for body in ({"profile_id": str(theirs.id), "id": "4.brings_hands", "done": True},
                 {"profile_id": str(nora.id), "id": "4.no_such_line", "done": True}):
        res = await client.post("/daily/milestones", headers=_auth(user_id), json=body)
        assert res.status_code == 404, body
    assert (await client.get("/daily")).status_code == 401


@db
async def test_an_account_with_no_child_is_not_found(client):
    user_id = await make_user()

    assert (await client.get("/daily", headers=_auth(user_id))).status_code == 404


@db
async def test_a_lapsed_subscription_can_still_tick(client):
    """It spends nothing and it is her record: the same door as Historial."""
    user_id = await make_user(subscription_status="none", created_days_ago=400)
    nora = await _child(user_id)

    res = await client.post("/daily/milestones", headers=_auth(user_id), json={
        "profile_id": str(nora.id), "id": "4.brings_hands", "done": True})

    assert res.status_code == 200
