"""`record`: what she tells the app to note, extracted, guarded, confirmed (AGENT_GRAPH step 4).

Extraction is rules first (free, deterministic, works when the small model
is rate-limited, as it was in production on 2026-10-23) and the model only
for what the rules cannot read; anything unreadable is still kept as a note.
The value goes through the guard before the card: a temperature of alarm is
never saved without the referral. What comes back from the browser on
confirm is validated again, because the browser is not trusted.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from adelia.agent import record as rec

MADRID = ZoneInfo("Europe/Madrid")
NOW = datetime(2026, 10, 23, 18, 0, tzinfo=MADRID)  # a Friday at 18:00


@pytest.mark.parametrize("text, kind, value, unit", [
    ("hoy ha tenido 37,8 a las 5 de la tarde", "temperature", 37.8, "°C"),
    ("hoy ha tenido 38 de fiebre a las 8", "temperature", 38.0, "°C"),
    ("se ha tomado 150 ml a las 4", "feed", 150.0, "ml"),
    ("ha mamado 6 veces hoy", "feed", 6.0, "count"),
    ("ha dormido 3 h seguidas esta noche", "sleep", 3.0, "h"),
    ("hoy ha hecho 2 cacas blanditas", "stool", 2.0, "count"),
    ("ha mojado 5 panales hoy", "nappy", 5.0, "count"),
    ("en la revision ha pesado 7,2 kg", "weight", 7.2, "kg"),
    ("le he dado 2,5 ml de apiretal a las 22", "medication", 2.5, "ml"),
    ("ha vomitado 1 vez despues del biberon de la noche", "symptom", 1.0, "count"),
    ("had 2 bottles of 150 ml today", "feed", 150.0, "ml"),
    ("slept 4 hours straight last night", "sleep", 4.0, "h"),
    ("a dormi 3 h cette nuit", "sleep", 3.0, "h"),
    ("elle a bu 120 ml a 16h", "feed", 120.0, "ml"),
])
def test_the_rules_read_the_diary_lines_a_mother_writes(text, kind, value, unit):
    draft = rec.extract_by_rules(text, now=NOW)
    assert draft is not None, text
    assert (draft.kind, draft.value, draft.unit) == (kind, value, unit)
    assert draft.text == text


def test_every_record_line_of_the_routing_set_is_read_by_the_rules():
    """The 12 Spanish `record` messages of the evaluation set: none falls to
    the model, so recording works with the classifier down."""
    data = json.loads((Path(__file__).parent / "data" / "routing_es.json").read_text())
    lines = [i["text"] for i in data["items"] if i["intent"] == "record"]
    assert len(lines) >= 10
    for line in lines:
        assert rec.extract_by_rules(line, now=NOW) is not None, line


@pytest.mark.parametrize("text, hour, days_back", [
    ("hoy ha tenido 37,8 a las 5 de la tarde", 17, 0),
    ("se ha tomado 150 ml a las 4", 16, 0),        # 4 at 18:00 means 16:00, not 04:00
    ("le he dado 2,5 ml de apiretal a las 22", 22, 1),  # 22:00 has not happened yet today
    ("ayer ha tenido 37,5 a las 9", 9, 1),
    ("hoy ha tenido 37,8", 18, 0),                  # no hour: now
])
def test_the_hour_she_says_is_the_hour_stored(text, hour, days_back):
    draft = rec.extract_by_rules(text, now=NOW)
    local = draft.observed_at.astimezone(MADRID)
    assert local.hour == hour
    assert local.date() == (NOW - timedelta(days=days_back)).date()


def test_a_line_the_rules_cannot_read_is_none():
    assert rec.extract_by_rules("hoy ha estado muy contento en la guarde", now=NOW) is None


async def test_the_model_fills_what_the_rules_cannot_read():
    async def _model(system, user, *, provider=None):
        return json.dumps({"kind": "symptom", "value": None, "unit": None, "time": "10:30",
                           "day": "today"})

    draft = await rec.extract_record("le ha salido un sarpullido en la tripa", locale="es",
                                     now=NOW, complete_json=_model)
    assert draft.kind == "symptom" and draft.value is None
    # The model fills WHAT it is. Its 10:30 is in no word of hers: the note is of now.
    assert draft.observed_at == NOW


@pytest.mark.parametrize("answer", [
    {"time": "03:15", "day": "yesterday"},
    {"time": "23:59", "day": "today"},
    {"time": "10:30"},
    {"day": "yesterday"},
    {"observed_at": "2024-01-01T08:00:00+01:00", "time": "08:00", "day": "2024-01-01"},
])
async def test_the_model_never_says_when(answer):
    """`observed_at` comes from her words, read by the rules, or from the clock.
    Until 2026-12-14 the model's "time" and "day" were stored whenever the line
    named no day, so a note could land at an hour, or on a day, nobody wrote."""
    async def _model(system, user, *, provider=None):
        return json.dumps({"kind": "symptom", "value": None, "unit": None, **answer})

    draft = await rec.extract_record("le ha salido un sarpullido en la tripa", locale="es",
                                     now=NOW, complete_json=_model)
    assert draft.kind == "symptom"
    assert draft.observed_at == NOW and draft.timed


async def test_the_hour_she_wrote_wins_over_the_models():
    """The other half: when she does say when, the rules read it and the model's
    opinion about the hour changes nothing."""
    async def _model(system, user, *, provider=None):
        return json.dumps({"kind": "symptom", "value": None, "unit": None, "time": "23:00",
                           "day": "today"})

    draft = await rec.extract_record("ayer a las 9 le salió un sarpullido en la tripa",
                                     locale="es", now=NOW, complete_json=_model)
    assert draft.kind == "symptom"
    local = draft.observed_at.astimezone(MADRID)
    assert (local.date(), local.hour, local.minute) == ((NOW - timedelta(days=1)).date(), 9, 0)


async def test_the_model_is_not_asked_when():
    """Asking for a field we refuse to store invites the next change to store it."""
    seen = {}

    async def _model(system, user, *, provider=None):
        seen["system"] = system
        return json.dumps({"kind": "note", "value": None, "unit": None})

    await rec.extract_record("le ha salido un sarpullido en la tripa", locale="es", now=NOW,
                             complete_json=_model)
    assert '"kind"' in seen["system"]
    assert '"time"' not in seen["system"] and '"day"' not in seen["system"]


async def test_a_dead_model_still_keeps_the_line_as_a_note():
    async def _boom(system, user, *, provider=None):
        raise RuntimeError("429")

    draft = await rec.extract_record("hoy ha estado muy contento en la guarde", locale="es",
                                     now=NOW, complete_json=_boom)
    assert draft.kind == "note" and draft.value is None
    assert draft.text == "hoy ha estado muy contento en la guarde"


async def test_a_model_answer_out_of_range_is_not_trusted():
    async def _model(system, user, *, provider=None):
        return json.dumps({"kind": "temperature", "value": 378, "unit": "°C"})

    draft = await rec.extract_record("tenía treinta y siete ocho", locale="es", now=NOW,
                                     complete_json=_model)
    assert draft.kind == "note"


# --- the guard on the value -------------------------------------------------------


def test_a_fever_under_three_months_is_a_red_flag_whatever_the_wording():
    draft = rec.RecordDraft("temperature", 38.2, "°C", NOW, "treinta y ocho dos")
    flag = rec.value_flag(draft, age_months=2)
    assert flag is not None and flag.code == "fever_under_3_months"


@pytest.mark.parametrize("age, value", [(5, 38.2), (2, 37.6), (None, 38.5)])
def test_no_flag_outside_the_rule(age, value):
    draft = rec.RecordDraft("temperature", value, "°C", NOW, "x")
    assert rec.value_flag(draft, age_months=age) is None


# --- the card and the write --------------------------------------------------------


def test_the_card_shows_the_entry_exactly_as_it_will_be_saved():
    draft = rec.RecordDraft("temperature", 37.8, "°C", NOW.replace(hour=16, minute=10),
                            "hoy ha tenido 37,8")
    card = rec.confirm_card(draft, locale="es", now=NOW)
    assert card["type"] == "confirm"
    assert card["payload"]["tool_name"] == rec.RECORD_TOOL
    assert card["payload"]["title"] == "¿Lo anoto así?"
    assert card["payload"]["body"] == "Temperatura: 37,8 °C, hoy a las 16:10"
    args = card["payload"]["tool_args"]
    assert rec.validate_args(args, now=NOW) == draft


@pytest.mark.parametrize("bad", [
    {"kind": "horoscope"},
    {"value": 378},
    {"unit": "kg"},
    {"observed_at": "2026-09-01T10:00:00+02:00"},   # older than a week
    {"observed_at": "2026-10-24T10:00:00+02:00"},   # tomorrow
    {"text": "x" * 501},
    {"observed_at": "not a date"},
])
def test_args_back_from_the_browser_are_validated_again(bad):
    draft = rec.RecordDraft("temperature", 37.8, "°C", NOW, "hoy ha tenido 37,8")
    args = {**rec.draft_args(draft), **bad}
    assert rec.validate_args(args, now=NOW) is None


@pytest.mark.parametrize("locale, previous, expected", [
    ("es", None, "Anotado: 37,8 °C, hoy a las 16:10."),
    ("es", ("yesterday", 37.2), "Anotado: 37,8 °C, hoy a las 16:10. La anterior: ayer, 37,2 °C."),
    ("en", ("yesterday", 37.2), "Noted: 37.8 °C, today at 16:10. The one before: yesterday, 37.2 °C."),
])
def test_the_reply_is_one_line_with_the_comparison(locale, previous, expected):
    draft = rec.RecordDraft("temperature", 37.8, "°C", NOW.replace(hour=16, minute=10), "x")
    prev = None
    if previous is not None:
        prev = rec.RecordDraft("temperature", previous[1], "°C",
                               NOW.replace(hour=20, minute=0) - timedelta(days=1), "y")
    reply = rec.recorded_reply(draft, prev, locale=locale, now=NOW)
    assert reply.replace(" ", " ") == expected
    assert "\n" not in reply and "—" not in reply


# --- the day she names, from birth (2026-11-24) ---------------------------------------
# Until then only "hoy", "ayer" and a clock were read: «al nacer pesó 3,2 kg» was
# stored as today's weight, a fall of four kilos on her curve, and the card could not
# go back more than a week. AdelIA keeps everything from birth (ADELIA_SIMPLE.md).

BORN = date(2026, 3, 2)  # seven months old on NOW


@pytest.mark.parametrize("text, kind, value, day", [
    ("al nacer pesó 3,2 kg", "weight", 3.2, BORN),
    ("at birth she weighed 3.2 kg", "weight", 3.2, BORN),
    ("à la naissance il pesait 3,2 kg", "weight", 3.2, BORN),
    ("a los 2 meses pesaba 5,1 kg", "weight", 5.1, date(2026, 5, 2)),
    ("con 4 meses pesó 6,3 kg", "weight", 6.3, date(2026, 7, 2)),
    ("at 2 months she weighed 5.1 kg", "weight", 5.1, date(2026, 5, 2)),
    ("à 2 mois il pesait 5,1 kg", "weight", 5.1, date(2026, 5, 2)),
    ("el 12 de octubre pesó 7,1 kg", "weight", 7.1, date(2026, 10, 12)),
    ("on 12 October she weighed 7.1 kg", "weight", 7.1, date(2026, 10, 12)),
    ("on October 12 she weighed 7.1 kg", "weight", 7.1, date(2026, 10, 12)),
    ("le 12 octobre il pesait 7,1 kg", "weight", 7.1, date(2026, 10, 12)),
    ("el 12/10 pesó 7,1 kg", "weight", 7.1, date(2026, 10, 12)),
    ("el 2/3/2026 pesó 3,3 kg", "weight", 3.3, BORN),
    ("hace 3 semanas pesó 6,8 kg", "weight", 6.8, date(2026, 10, 2)),
    ("hace un mes tuvo 38,5 de fiebre", "temperature", 38.5, date(2026, 9, 23)),
    ("2 weeks ago she weighed 6.9 kg", "weight", 6.9, date(2026, 10, 9)),
    ("il y a 2 jours elle a bu 120 ml", "feed", 120.0, date(2026, 10, 21)),
    ("anteayer se tomó 150 ml", "feed", 150.0, date(2026, 10, 21)),
])
def test_a_day_she_names_is_the_day_stored(text, kind, value, day):
    draft = rec.extract_by_rules(text, now=NOW, born=BORN)
    assert draft is not None, text
    assert (draft.kind, draft.value) == (kind, value), text
    assert draft.observed_at.astimezone(MADRID).date() == day, text
    assert draft.timed is False, text  # she said the day, not the hour


def test_a_day_without_an_hour_sits_at_midday_and_reads_without_one():
    draft = rec.extract_by_rules("al nacer pesó 3,2 kg", now=NOW, born=BORN)
    local = draft.observed_at.astimezone(MADRID)
    assert (local.hour, local.minute) == (12, 0)
    assert rec.summary(draft, locale="es", now=NOW) == "Peso: 3,2 kg, el 02/03"
    assert rec.recorded_reply(draft, None, locale="es", now=NOW) == "Anotado: 3,2 kg, el 02/03."


def test_a_day_and_an_hour_are_both_kept():
    draft = rec.extract_by_rules("el 12 de octubre a las 10 de la noche tuvo 38,5 de fiebre",
                                 now=NOW, born=BORN)
    local = draft.observed_at.astimezone(MADRID)
    assert (draft.kind, local.date(), local.hour, draft.timed) == (
        "temperature", date(2026, 10, 12), 22, True)


def test_a_day_of_another_year_says_the_year():
    january = datetime(2027, 1, 10, 9, 0, tzinfo=MADRID)
    draft = rec.extract_by_rules("el 12 de octubre pesó 7,1 kg", now=january, born=BORN)
    assert draft.observed_at.astimezone(MADRID).date() == date(2026, 10, 12)
    assert rec.summary(draft, locale="es", now=january) == "Peso: 7,1 kg, el 12/10/26"


def test_today_named_by_its_date_in_the_morning_is_not_put_in_the_afternoon():
    morning = datetime(2026, 10, 23, 9, 0, tzinfo=MADRID)
    draft = rec.extract_by_rules("el 23 de octubre pesó 7,3 kg", now=morning, born=BORN)
    assert draft.kind == "weight" and draft.observed_at <= morning
    assert rec.summary(draft, locale="es", now=morning) == "Peso: 7,3 kg, hoy"


@pytest.mark.parametrize("text, born", [
    ("el 12/10/2025 pesó 3 kg", BORN),       # before she was born
    ("hace 2 años pesó 3 kg", BORN),          # the same
    ("el 30 de octubre pesó 7 kg", BORN),     # not yet this year, and last year is before birth
    ("al nacer pesó 3,2 kg", None),           # the profile has no date of birth
    ("el 12 de octubre pesó 7,1 kg", None),   # no date of birth: the week that always held
])
def test_a_day_the_record_cannot_hold_keeps_her_words_and_no_number(text, born):
    """A number at a wrong date is worse than no number: it lands on her curve."""
    draft = rec.extract_by_rules(text, now=NOW, born=born)
    assert (draft.kind, draft.value, draft.unit) == ("note", None, None)
    assert draft.text == text and draft.observed_at == NOW


def test_fractions_are_not_dates():
    draft = rec.extract_by_rules("se ha tomado 1/2 biberón de 120 ml", now=NOW, born=BORN)
    assert draft.kind == "feed" and draft.observed_at == NOW and draft.timed


async def test_the_day_she_names_wins_over_the_models_today():
    async def _model(system, user, *, provider=None):
        return json.dumps({"kind": "vaccine", "value": None, "unit": None, "time": None,
                           "day": "today"})

    draft = await rec.extract_record("a los 2 meses le pusieron la vacuna del rotavirus",
                                     locale="es", now=NOW, complete_json=_model, born=BORN)
    assert draft.kind == "vaccine"
    assert draft.observed_at.astimezone(MADRID).date() == date(2026, 5, 2)
    assert draft.timed is False


async def test_a_note_keeps_the_day_she_named():
    async def _boom(system, user, *, provider=None):
        raise RuntimeError("429")

    draft = await rec.extract_record("el 12 de octubre empezó la guarde", locale="es", now=NOW,
                                     complete_json=_boom, born=BORN)
    assert draft.kind == "note"
    assert draft.observed_at.astimezone(MADRID).date() == date(2026, 10, 12)


def test_with_her_date_of_birth_the_card_goes_back_to_birth_and_no_further():
    birth = rec.extract_by_rules("al nacer pesó 3,2 kg", now=NOW, born=BORN)
    args = rec.draft_args(birth)
    assert args["timed"] is False
    assert rec.validate_args(args, now=NOW, born=BORN) == birth
    # Without the date of birth, the week that always held still holds.
    assert rec.validate_args(args, now=NOW) is None
    the_day_before = {**args, "observed_at": "2026-03-01T12:00:00+01:00"}
    assert rec.validate_args(the_day_before, now=NOW, born=BORN) is None
    assert rec.validate_args({**args, "timed": "no"}, now=NOW, born=BORN) is None


# --- when, read by the rules (review of the stack, 2026-12-14) -------------------------
# Each of these stored a real number at a moment she never said. A number at the
# wrong day or hour lands on her child's curve; a line the rules cannot place keeps
# her words as a note with no number, and she can say it again.


@pytest.mark.parametrize("text", [
    "a los 12 meses pesó 9,5 kg",        # she is seven months old: March 2027
    "el 30/10/2026 pesó 7 kg",           # next Friday
    "el 30 de octubre de 2026 pesó 7 kg",
    "on 30 October 2026 she weighed 7 kg",
    "el 25/12/26 a las 10 pesó 7 kg",
])
def test_a_day_still_to_come_keeps_her_words_and_no_number(text):
    """A day with no hour is stored at midday, and that midday was capped at now so
    that today named by its date stayed in the past. The cap caught every later day
    too: «a los 12 meses pesó 9,5 kg» of a four-month-old was confirmed as today's
    weight."""
    draft = rec.extract_by_rules(text, now=NOW, born=BORN)
    assert (draft.kind, draft.value, draft.unit) == ("note", None, None), text
    assert draft.text == text and draft.observed_at == NOW


@pytest.mark.parametrize("text", [
    "hoy ha pesado 7,2 kg, al nacer pesó 3,2 kg",
    "ha pesado 7 kg, hace 2 semanas pesaba 6,5 kg",
    "al nacer pesó 3,2 kg y a los 2 meses 5,1 kg",
    "al nacer pesó 3,2 kg, ayer tuvo 38",
    "anteayer se tomó 150 ml por la mañana y 120 ml por la tarde",
    "today she weighed 7.2 kg, at birth 3.2 kg",
    "aujourd'hui elle pèse 7,2 kg, à la naissance 3,2 kg",
])
def test_two_days_or_two_values_in_a_dated_line_keep_her_words_and_no_number(text):
    """The day and the value were each read from their first mention: «hoy ha
    pesado 7,2 kg, al nacer pesó 3,2 kg» stored 7,2 kg on the day she was born,
    and «ha pesado 7 kg, hace 2 semanas pesaba 6,5 kg» stored today's 7 kg two
    weeks back. The rules cannot tell which value goes with which day."""
    draft = rec.extract_by_rules(text, now=NOW, born=BORN)
    assert draft is not None, text
    assert (draft.kind, draft.value, draft.unit) == ("note", None, None), text
    assert draft.text == text and draft.observed_at == NOW


async def test_a_line_about_two_days_is_a_note_of_now_on_every_path():
    """The model path and the note fallback read the moment with the same rule."""
    async def _model(system, user, *, provider=None):
        return json.dumps({"kind": "symptom", "value": None, "unit": None})

    draft = await rec.extract_record("hoy está bien, al nacer estuvo en la incubadora",
                                     locale="es", now=NOW, complete_json=_model, born=BORN)
    assert draft.kind == "note" and draft.observed_at == NOW


def test_today_said_twice_is_one_day():
    draft = rec.extract_by_rules("hoy, 23 de octubre, pesó 7,3 kg", now=NOW, born=BORN)
    assert (draft.kind, draft.value) == ("weight", 7.3)
    assert rec.summary(draft, locale="es", now=NOW) == "Peso: 7,3 kg, hoy"


@pytest.mark.parametrize("text, kind, value", [
    ("hace 3 dias que tiene 38,5", "temperature", 38.5),
    ("desde hace 3 dias tiene 38,5", "temperature", 38.5),
    ("lleva de 2 a 3 dias con 38,5", "temperature", 38.5),
    ("hace 2 dias que no hace caca, hoy ha hecho 2 cacas", "stool", 2.0),
    ("il y a 3 jours qu'elle a 38,5", "temperature", 38.5),
    ("since 3 days ago she has had 38.5", "temperature", 38.5),
])
def test_how_long_is_not_when(text, kind, value):
    """«Hace 3 días que tiene 38,5» is a fever she has today, for three days. It was
    read as a date and stored as one reading three days back; «de 2 a 3 días» was
    read as the age of three days and stored in her first week of life."""
    draft = rec.extract_by_rules(text, now=NOW, born=BORN)
    assert draft is not None, text
    assert (draft.kind, draft.value) == (kind, value), text
    assert draft.observed_at == NOW and draft.timed, text
    # Nor is it "a reading with its own day" for the route node any more.
    assert rec.dated_reading(text) is False, text


@pytest.mark.parametrize("text, days", [
    ("hace 3 días que le pusieron la vacuna", 3),
    ("hace ya dos semanas que le pusieron la vacuna de los 4 meses", 14),
    ("Hace una semana que se cayó de la cama", 7),
    ("hace 2 días que le pusieron esta vacuna", 2),
    ("it's been 3 days since she had her vaccine", 3),
    ("two weeks since her vaccine", 14),
    ("il y a 3 jours qu'on lui a fait le vaccin", 3),
    ("ça fait deux semaines qu’elle a eu son vaccin", 14),
])
async def test_three_days_since_it_happened_is_a_date(text, days):
    """Question 28: «hace 3 días que le pusieron la vacuna» was noted as of today.
    The kind is the model's, the day is the rules'."""
    async def _model(system, user, *, provider=None):
        return json.dumps({"kind": "vaccine", "value": None, "unit": None})

    draft = await rec.extract_record(text, locale="es", now=NOW, complete_json=_model, born=BORN)
    assert draft.kind == "vaccine" and not draft.timed, text
    assert draft.observed_at.astimezone(MADRID).date() == NOW.date() - timedelta(days=days), text


@pytest.mark.parametrize("text, kind, value, days", [
    ("hace 2 semanas que pesó 6,8 kg", "weight", 6.8, 14),
    ("hace 2 semanas que pesó 6,8 kg y midió 66 cm", "weight", 6.8, 14),
    ("il y a 2 jours qu'elle a bu 120 ml", "feed", 120.0, 2),
    # The day is the vaccine's; the reading is of now, or of yesterday.
    ("hace 3 días que le pusieron la vacuna y tiene 37,8", "temperature", 37.8, 0),
    ("hace 3 días que le pusieron la vacuna de los 4 meses y hoy ha tenido 37,8",
     "temperature", 37.8, 0),
    ("hace 3 días que le pusieron la vacuna, ayer tuvo 38,2", "temperature", 38.2, 1),
    ("it's been 3 days since her vaccine and she has 38.2", "temperature", 38.2, 0),
    # Still going on: how long, as before.
    ("hace 2 semanas que pesa 6,8 kg", "weight", 6.8, 0),
    ("ça fait 3 jours qu'elle a 38,5", "temperature", 38.5, 0),
    ("hace 3 días que está con 38,5", "temperature", 38.5, 0),
])
def test_a_reading_after_that_many_days_goes_to_its_own_day(text, kind, value, days):
    draft = rec.extract_by_rules(text, now=NOW, born=BORN)
    assert draft is not None and (draft.kind, draft.value) == (kind, value), text
    assert draft.observed_at.astimezone(MADRID).date() == NOW.date() - timedelta(days=days), text


def test_two_numbers_of_two_days_keep_her_words_and_no_number():
    draft = rec.extract_by_rules("hace 2 semanas que pesó 6,8 kg y hoy pesa 7,1 kg",
                                 now=NOW, born=BORN)
    assert (draft.kind, draft.value) == ("note", None)


@pytest.mark.parametrize("text", [
    "hace 3 semanas pesó 6,8 kg",
    "hace 3 semanas que pesó 6,8 kg",
    "il y a 2 jours elle a bu 120 ml",
    "2 weeks ago she weighed 6.9 kg",
    "a los 2 meses pesaba 5,1 kg",
])
def test_a_true_day_is_still_a_dated_reading(text):
    assert rec.dated_reading(text) is True, text


@pytest.mark.parametrize("text, now_hm, day_back, clock", [
    ("a las 00:30 ha tomado 90 ml", (14, 0), 0, (0, 30)),
    ("a las 12 de la noche tomó 120 ml", (9, 30), 0, (0, 0)),
    ("a las 12 de la madrugada tomó 90 ml", (18, 0), 0, (0, 0)),
    ("at 12 am she had 90 ml", (18, 0), 0, (0, 0)),
    # Noon stays noon.
    ("at 12 pm she had 90 ml", (18, 0), 0, (12, 0)),
    ("a las 12 de la tarde tomó 90 ml", (18, 0), 0, (12, 0)),
    ("a las 12 de la mañana tomó 90 ml", (18, 0), 0, (12, 0)),
    ("elle a bu 90 ml à 12h du matin", (18, 0), 0, (12, 0)),
])
def test_midnight_is_not_noon(text, now_hm, day_back, clock):
    """A feed at half past midnight, written after lunch, was stored at 12:30: an
    hour 0 got the "or twelve hours later" guess meant for «a las 4». And «a las 12
    de la noche» was 12:00, of the day before when she wrote it in the morning."""
    now = NOW.replace(hour=now_hm[0], minute=now_hm[1])
    draft = rec.extract_by_rules(text, now=now)
    local = draft.observed_at.astimezone(MADRID)
    assert draft.kind == "feed" and draft.timed, text
    assert (local.date(), local.hour, local.minute) == (
        (now - timedelta(days=day_back)).date(), *clock), text


@pytest.mark.parametrize("text, now_hm, day_back, clock", [
    # Question 29: the latest of 00:00 and 12:00 that has already happened.
    ("a las 12 ha tomado 90 ml", (9, 30), 0, (0, 0)),
    ("a las 12 ha tomado 90 ml", (0, 5), 0, (0, 0)),
    ("a las 12 ha tomado 90 ml", (13, 0), 0, (12, 0)),
    ("a las 12 ha tomado 90 ml", (23, 50), 0, (12, 0)),
    ("a las 12:30 ha tomado 90 ml", (9, 30), 0, (0, 30)),
    ("a las 12:30 ha tomado 90 ml", (0, 5), 1, (12, 30)),
    ("at 12 she had 90 ml", (9, 30), 0, (0, 0)),
    # The other bare hours follow the same rule, and did already.
    ("a la 1 ha tomado 90 ml", (9, 30), 0, (1, 0)),
    ("a la 1 ha tomado 90 ml", (18, 0), 0, (13, 0)),
    ("a las 11 ha tomado 90 ml", (9, 30), 1, (23, 0)),
    ("a las 8 ha tomado 90 ml", (21, 0), 0, (20, 0)),
    ("a las 8 ha tomado 90 ml", (0, 30), 1, (20, 0)),
    # One reading only: over 12, or written with its zero.
    ("a las 22 ha tomado 90 ml", (9, 30), 1, (22, 0)),
    ("a las 00:30 ha tomado 90 ml", (0, 5), 1, (0, 30)),
    # With the part of the day it is not a bare hour.
    ("esta mañana a las 8 ha tomado 90 ml", (21, 0), 0, (8, 0)),
    ("esta tarde a las 4 ha tomado 90 ml", (18, 0), 0, (16, 0)),
    ("anoche a las 11 tomó 90 ml", (13, 0), 1, (23, 0)),
    ("anoche a las 3 tomó 90 ml", (18, 0), 0, (3, 0)),
    ("anoche a las 8 tomó 90 ml", (22, 0), 0, (8, 0)),
    ("last night at 12 she had 90 ml", (18, 0), 0, (0, 0)),
    ("ce matin elle a bu 90 ml à 8h", (21, 0), 0, (8, 0)),
])
def test_a_bare_hour_is_the_latest_of_its_two_readings(text, now_hm, day_back, clock):
    now = NOW.replace(hour=now_hm[0], minute=now_hm[1])
    draft = rec.extract_by_rules(text, now=now)
    local = draft.observed_at.astimezone(MADRID)
    assert draft.kind == "feed" and draft.timed, text
    assert (local.date(), local.hour, local.minute) == (
        (now - timedelta(days=day_back)).date(), *clock), text


@pytest.mark.parametrize("text, day, hour", [
    ("ayer a las 9 tomó 90 ml", date(2026, 10, 22), 9),  # as written
    ("ayer por la tarde a las 4 tomó 90 ml", date(2026, 10, 22), 16),
    ("ayer a las 11 por la noche tomó 90 ml", date(2026, 10, 22), 23),
    ("el 12 de octubre por la tarde a las 5 tomó 90 ml", date(2026, 10, 12), 17),
    ("el 12 de octubre a las 5 tomó 90 ml", date(2026, 10, 12), 5),
])
def test_an_hour_of_another_day_is_as_written_unless_she_says_the_part(text, day, hour):
    draft = rec.extract_by_rules(text, now=NOW, born=BORN)
    local = draft.observed_at.astimezone(MADRID)
    assert (local.date(), local.hour) == (day, hour), text


def test_midnight_of_a_day_she_names_is_that_days_first_minute():
    draft = rec.extract_by_rules("el 12 de octubre a las 12 de la noche tomó 90 ml",
                                 now=NOW, born=BORN)
    local = draft.observed_at.astimezone(MADRID)
    assert (local.date(), local.hour, local.minute) == (date(2026, 10, 12), 0, 0)
    assert rec.summary(draft, locale="es", now=NOW) == "Toma: 90 ml, el 12/10 a las 00:00"


@pytest.mark.parametrize("text, kind, value", [
    ("ha subido a 7 kg", "weight", 7.0),
    ("hoy ha tomado de 3 a 4 biberones", "feed", 4.0),
    ("ha dormido de 3 a 4 h", "sleep", 4.0),
    ("she is now at 7.5 kg", "weight", 7.5),
])
def test_a_quantity_is_not_an_hour(text, kind, value):
    """«Ha subido a 7 kg» was stored at 07:00 and «de 3 a 4 biberones» at 04:00: the
    bare "a <n>" kept for the French «à 16h» read any number as an hour."""
    draft = rec.extract_by_rules(text, now=NOW)
    assert (draft.kind, draft.value) == (kind, value), text
    assert draft.observed_at == NOW, text


@pytest.mark.parametrize("text, clock", [
    ("elle a bu 120 ml à 16h", (16, 0)),
    ("elle a bu 120 ml à 16 h", (16, 0)),
    ("elle a bu 120 ml à 16h30", (16, 30)),
    ("elle a bu 120 ml à 16:30", (16, 30)),
    ("a la 1 ha tomado 90 ml", (13, 0)),
    ("at 4 pm she had 150 ml", (16, 0)),
    ("a las 10.30 ha tomado 90 ml", (10, 30)),
])
def test_an_hour_written_as_one_is_still_read(text, clock):
    draft = rec.extract_by_rules(text, now=NOW)
    local = draft.observed_at.astimezone(MADRID)
    assert (local.date(), local.hour, local.minute) == (NOW.date(), *clock), text


@pytest.mark.parametrize("text, locale, shown", [
    ("ayer pesó 6,2 kg", "es", "Peso: 6,2 kg, ayer"),
    ("yesterday she weighed 6.2 kg", "en", "Weight: 6.2 kg, yesterday"),
    ("hier elle a bu 120 ml", "es", "Toma: 120 ml, ayer"),
])
def test_yesterday_without_an_hour_is_the_day_alone(text, locale, shown):
    """«Ayer pesó 6,2 kg» written at 15:37 was stored at yesterday 15:37 and read
    back as "ayer a las 15:37", an hour she never said. Like any day she names, it
    is that day at midday and reads without an hour."""
    now = NOW.replace(hour=15, minute=37, second=21)
    draft = rec.extract_by_rules(text, now=now)
    local = draft.observed_at.astimezone(MADRID)
    assert (local.date(), local.hour, local.minute) == ((now - timedelta(days=1)).date(), 12, 0)
    assert draft.timed is False
    assert rec.summary(draft, locale=locale, now=now) == shown
    assert rec.validate_args(rec.draft_args(draft), now=now) == draft


@pytest.mark.parametrize("hour, minute", [(0, 5), (10, 0), (15, 0), (23, 50)])
def test_a_week_back_is_a_week_of_days_whatever_the_hour(hour, minute):
    """Without a date of birth a note goes back a week. The week was counted to the
    minute, against a note stored at 12:00: «hace una semana pesó 6,8 kg» was a
    weight when written at 10:00 and a note with no number at 15:00."""
    now = NOW.replace(hour=hour, minute=minute)
    draft = rec.extract_by_rules("hace una semana pesó 6,8 kg", now=now)
    assert (draft.kind, draft.value) == ("weight", 6.8)
    assert draft.observed_at.astimezone(MADRID).date() == now.date() - timedelta(days=7)
    assert rec.validate_args(rec.draft_args(draft), now=now) == draft
    eight = rec.extract_by_rules("hace 8 dias pesó 6,8 kg", now=now)
    assert (eight.kind, eight.value) == ("note", None)


def test_a_date_of_birth_still_to_come_is_one_we_do_not_know():
    """A typo or a pregnancy in the profile. With it as the floor, every card she
    was offered was one the write refused."""
    to_come = NOW.date() + timedelta(days=30)
    draft = rec.extract_by_rules("hoy ha tomado 90 ml", now=NOW, born=to_come)
    assert (draft.kind, draft.value) == ("feed", 90.0)
    assert rec.validate_args(rec.draft_args(draft), now=NOW, born=to_come) == draft
    at_birth = rec.extract_by_rules("al nacer pesó 3,2 kg", now=NOW, born=to_come)
    assert (at_birth.kind, at_birth.value) == ("note", None)


def test_an_hour_before_she_was_born_is_not_offered_as_a_card():
    """Born today, 09:05: «a las 22 ha tomado 30 ml» reads as yesterday at 22:00,
    before the birth. The card was offered and the confirm then refused it."""
    now = NOW.replace(hour=9, minute=5)
    draft = rec.extract_by_rules("a las 22 ha tomado 30 ml", now=now, born=now.date())
    assert (draft.kind, draft.value) == ("note", None) and draft.observed_at == now
    yesterday = rec.extract_by_rules("ayer pesó 3,1 kg", now=now, born=now.date())
    assert (yesterday.kind, yesterday.value) == ("note", None)


@pytest.mark.parametrize("born", [None, BORN, NOW.date(), NOW.date() + timedelta(days=3)])
@pytest.mark.parametrize("hour", [0, 9, 15, 23])
@pytest.mark.parametrize("text", [
    "hoy ha tenido 37,8", "ha tomado 120 ml a las 4", "a las 22 ha tomado 30 ml",
    "ayer pesó 6,2 kg", "ayer ha tenido 37,5 a las 9", "hace una semana pesó 6,8 kg",
    "al nacer pesó 3,2 kg", "a los 2 meses pesaba 5,1 kg", "el 12 de octubre pesó 7,1 kg",
    "a las 12 de la noche tomó 120 ml", "a las 00:30 ha tomado 90 ml",
    "a las 12 ha tomado 120 ml", "anoche a las 11 tomó 90 ml",
    "hace 2 semanas que pesó 6,8 kg",
])
def test_every_card_the_rules_offer_is_one_the_write_accepts(text, hour, born):
    """The card and the write check the same thing, whatever the hour she writes at
    and whatever her profile says."""
    now = NOW.replace(hour=hour, minute=20)
    draft = rec.extract_by_rules(text, now=now, born=born)
    assert draft is not None, text
    assert rec.validate_args(rec.draft_args(draft), now=now, born=born) == draft, (text, draft)


# --- length, head circumference, grams and a check-up line (2026-12-14) ---------
# docs/specs/ADELIA_SIMPLE.md, point 2: "talla y perímetro craneal como tipos de
# anotación". Until migration 0030 «ya mide 72 cm» was routed here and kept as a
# sentence with no number.

BORN_JULY = date(2026, 7, 10)


@pytest.mark.parametrize("text, kind, value", [
    ("mide 68 cm", "length", 68.0),
    ("ya mide 68,5 cm", "length", 68.5),
    ("talla 68 cm", "length", 68.0),
    ("she is 68 cm long", "length", 68.0),
    ("elle mesure 68 cm", "length", 68.0),
    ("perímetro craneal 43 cm", "head", 43.0),
    ("perimetro cefalico de 43,5", "head", 43.5),
    ("PC 43", "head", 43.0),
    ("PC: 43,5 cm", "head", 43.5),
    ("43 cm de perímetro craneal", "head", 43.0),
    ("le han medido la cabeza y son 43 cm", "head", 43.0),
    ("mide 43 cm de perímetro craneal", "head", 43.0),
    ("her head circumference is 43 cm", "head", 43.0),
    ("périmètre crânien 43 cm", "head", 43.0),
    ("tour de tête 43 cm", "head", 43.0),
])
def test_the_rules_read_a_length_and_a_head_circumference(text, kind, value):
    draft = rec.extract_by_rules(text, now=NOW)
    assert draft is not None, text
    assert (draft.kind, draft.value, draft.unit, draft.also) == (kind, value, "cm", ())


@pytest.mark.parametrize("text", [
    "talla 68",              # a size of clothes
    "usa la talla 68",
    "68 cm",                 # of what?
    "ha comido 120 g de puré",
])
def test_a_number_the_rules_cannot_name_is_not_a_measurement(text):
    assert rec.extract_by_rules(text, now=NOW) is None


def test_a_head_named_without_its_unit_is_not_read_as_a_fever():
    """«Perímetro craneal 38»: the bare 38 is the number the guard reads as a
    temperature, and a card "Temperatura: 38 °C" would have gone to the referral
    of an under-3-months."""
    draft = rec.extract_by_rules("perímetro craneal 38", now=NOW)
    assert (draft.kind, draft.value, draft.unit) == ("head", 38.0, "cm")
    fever = rec.extract_by_rules("tiene 38,5 de fiebre", now=NOW)
    assert (fever.kind, fever.value) == ("temperature", 38.5)


@pytest.mark.parametrize("text, kg", [
    ("al nacer pesó 3250 g", 3.25),
    ("al nacer pesó 3.250 g", 3.25),
    ("pesó 3205 gramos al nacer", 3.205),
    ("pesó 850 g al nacer", 0.85),      # born very early: under the old 1,5 kg floor
    ("she weighed 3250 g at birth", 3.25),
])
def test_a_weight_in_grams_is_a_weight_in_kilos(text, kg):
    draft = rec.extract_by_rules(text, now=NOW, born=BORN_JULY)
    assert (draft.kind, draft.value, draft.unit) == ("weight", kg, "kg")
    assert draft.observed_at.date() == BORN_JULY and draft.timed is False


def test_a_weight_to_the_gram_reads_back_to_the_gram():
    """3205 g printed as "3,21 kg": five grams she never had."""
    draft = rec.extract_by_rules("pesó 3205 gramos al nacer", now=NOW, born=BORN_JULY)
    assert rec.summary(draft, locale="es", now=NOW) == "Peso: 3,205 kg, el 10/07"
    assert rec.entry_text(draft, locale="en") == "Weight: 3.205 kg"
    round_one = rec.extract_by_rules("ha pesado 7,2 kg", now=NOW)
    assert rec.summary(round_one, locale="es", now=NOW).startswith("Peso: 7,2 kg,")


@pytest.mark.parametrize("text", [
    "ha engordado 300 g",
    "ha engordado 0,5 kg",
    "ha ganado casi 400 gramos de peso",
    "she gained 0.4 kg",
])
def test_what_she_gained_is_not_what_she_weighs(text):
    """With the floor at 0,3 kg for babies born early, a gain would fit as a
    weight: 0,3 kg on the curve, and a fall of seven kilos in the summary."""
    assert rec.extract_by_rules(text, now=NOW) is None


def test_a_gain_next_to_a_weight_leaves_the_weight():
    draft = rec.extract_by_rules("ha engordado 300 g, ya pesa 7,2 kg", now=NOW)
    assert (draft.kind, draft.value) == ("weight", 7.2)
    to = rec.extract_by_rules("ha subido a 7 kg", now=NOW)
    assert (to.kind, to.value) == ("weight", 7.0)


async def test_the_model_cannot_turn_a_gain_into_a_weight():
    async def says_weight(system, user, **kwargs):
        return json.dumps({"kind": "weight", "value": 0.3, "unit": "kg"})

    draft = await rec.extract_record("ha engordado 300 g", locale="es", now=NOW,
                                     complete_json=says_weight)
    assert (draft.kind, draft.value) == ("note", None)
    assert draft.text == "ha engordado 300 g"


async def test_the_model_may_name_a_length_the_rules_could_not():
    async def says_length(system, user, **kwargs):
        assert "length and head" in system
        return json.dumps({"kind": "length", "value": 68, "unit": "cm"})

    draft = await rec.extract_record("ya llega a los sesenta y ocho centímetros", locale="es",
                                     now=NOW, complete_json=says_length)
    assert (draft.kind, draft.value, draft.unit) == ("length", 68.0, "cm")
    for value, unit in ((680, "cm"), (68, "kg"), (0.68, "m")):
        async def off(system, user, v=value, u=unit, **kwargs):
            return json.dumps({"kind": "length", "value": v, "unit": u})

        refused = await rec.extract_record("mide lo suyo", locale="es", now=NOW, complete_json=off)
        assert refused.kind == "note"


# What she lost or ate is not what she weighs (review of 2026-12-15).


@pytest.mark.parametrize("message", [
    "ha perdido 0,4 kg",
    "ha perdido 2 kg",
    "ha bajado 300 g de peso",
    "ha bajado de peso 300 g",
    "ha adelgazado 200 g, pesa menos",
    "perdió unos 250 g de peso",
    "she lost 300 g of weight",
    "elle a perdu 300 g de poids",
    "se ha comido 0,5 kg de fruta",
    "pesa 900 g",                       # seven months old: not her weight
])
def test_a_loss_or_a_meal_is_not_her_weight(message):
    assert rec.extract_by_rules(message, now=NOW, born=BORN) is None, message
    assert rec.extract_by_rules(message, now=NOW) is None, message


async def test_a_model_cannot_call_a_loss_or_a_meal_her_weight():
    for message, value in (("ha perdido 2 kg", 2.0), ("se ha comido 0,5 kg de fruta", 0.5)):
        async def says_weight(system, user, provider=None, value=value):
            return json.dumps({"kind": "weight", "value": value, "unit": "kg"})

        draft = await rec.extract_record(message, locale="es", now=NOW,
                                         complete_json=says_weight, born=BORN)
        assert (draft.kind, draft.value, draft.text) == ("note", None, message)


@pytest.mark.parametrize("message, kg", [
    ("ha bajado a 3,2 kg", 3.2),        # what she weighs now
    ("ha subido a 7 kg", 7.0),
    ("nació con peso bajo: pesa 2,3 kg", 2.3),
])
def test_where_the_weight_ended_up_is_her_weight(message, kg):
    draft = rec.extract_by_rules(message, now=NOW)
    assert (draft.kind, draft.value) == ("weight", kg)


def test_a_very_small_weight_is_hers_only_in_her_first_weeks():
    """A preterm of 24 weeks weighs about 0,6 kg and is weighed every day."""
    three_weeks_ago = NOW.date() - timedelta(days=21)
    draft = rec.extract_by_rules("hoy pesa 950 g", now=NOW, born=three_weeks_ago)
    assert (draft.kind, draft.value) == ("weight", 0.95)
    # Her birth weight, written down months later.
    born = rec.extract_by_rules("al nacer pesó 620 g", now=NOW, born=BORN)
    assert (born.value, born.observed_at.date()) == (0.62, BORN)
    # The same card, for a child of seven months or of unknown age, is refused.
    args = rec.draft_args(draft)
    assert rec.validate_args(args, now=NOW, born=three_weeks_ago) is not None
    assert rec.validate_args(args, now=NOW, born=BORN) is None
    assert rec.validate_args(args, now=NOW) is None


@pytest.mark.parametrize("weeks, last_day", [
    # Due on day 84, and sixty days more.
    (28, 144),
    # One week early and not preterm: the sixty days from birth, like any baby.
    (36, 88), (37, 60), (40, 60), (None, 60),
])
def test_a_preterm_keeps_her_small_weight_until_two_months_past_her_due_date(weeks, last_day):
    """Question 43, answered on 2026-12-15. A baby of 28 weeks may still be under
    1,5 kg when she is three months old by the calendar: sixty days from birth
    refused the weight her unit had just read out to her mother."""
    born = date(2026, 3, 2)
    for day, hers in ((last_day, True), (last_day + 1, False)):
        assert rec.plausible_weight(1.4, born + timedelta(days=day), born, weeks) is hers


async def test_a_baby_of_28_weeks_weighs_1_4_kg_on_day_90():
    """The same day for the three ways in: the rules, the model, and the card that
    comes back from the browser, its other measurements included."""
    born = NOW.date() - timedelta(days=90)
    draft = rec.extract_by_rules("hoy pesa 1,4 kg", now=NOW, born=born, weeks=28)
    assert (draft.kind, draft.value, draft.unit) == ("weight", 1.4, "kg")
    args = rec.draft_args(draft)
    assert rec.validate_args(args, now=NOW, born=born, weeks=28) == draft

    checkup = rec.extract_by_rules("mide 38 cm y pesa 1,4 kg", now=NOW, born=born, weeks=28)
    assert ("weight", 1.4) in [(p.kind, p.value) for p in rec._parts(checkup)]
    assert rec.validate_args(rec.draft_args(checkup), now=NOW, born=born, weeks=28) == checkup

    async def model(system, user, **_):
        return '{"kind": "weight", "value": 1.4, "unit": "kg"}'

    read = await rec.extract_record("la báscula de la uci marcaba uno coma cuatro", locale="es",
                                    now=NOW, complete_json=model, born=born, weeks=28)
    assert (read.kind, read.value) == ("weight", 1.4)

    # Born at term, or nobody has said when: that day it is not her weight.
    for weeks in (39, None):
        assert rec.extract_by_rules("hoy pesa 1,4 kg", now=NOW, born=born, weeks=weeks) is None
        assert rec.validate_args(args, now=NOW, born=born, weeks=weeks) is None
        read = await rec.extract_record("hoy pesa 1,4 kg", locale="es", now=NOW,
                                        complete_json=model, born=born, weeks=weeks)
        assert (read.kind, read.value) == ("note", None)


CHECKUP = "En la revisión: peso 7,2 kg, talla 68 cm, PC 43 cm"


@pytest.mark.parametrize("text, main, also", [
    (CHECKUP, ("weight", 7.2, "kg"), (("length", 68.0, "cm"), ("head", 43.0, "cm"))),
    ("pesa 7,2 kg, mide 68 cm y 43 de perímetro craneal", ("weight", 7.2, "kg"),
     (("length", 68.0, "cm"), ("head", 43.0, "cm"))),
    ("mide 68 cm y perímetro craneal 43 cm", ("head", 43.0, "cm"), (("length", 68.0, "cm"),)),
    ("weighs 7.2 kg and measures 68 cm", ("weight", 7.2, "kg"), (("length", 68.0, "cm"),)),
    ("elle pèse 7,2 kg et mesure 68 cm", ("weight", 7.2, "kg"), (("length", 68.0, "cm"),)),
])
def test_a_check_up_line_is_one_card_with_every_measurement(text, main, also):
    """A check-up gives three numbers and she writes them in one breath. The
    rules read the first and the card said "Peso: 7,2 kg": the other two were
    gone without a word."""
    draft = rec.extract_by_rules(text, now=NOW)
    assert (draft.kind, draft.value, draft.unit) == main
    assert draft.also == also


def test_the_check_up_card_says_each_number_with_its_name_and_comes_back_whole():
    draft = rec.extract_by_rules(CHECKUP, now=NOW)
    assert rec.summary(draft, locale="es", now=NOW) == (
        "Peso: 7,2 kg · Talla: 68 cm · Perímetro craneal: 43 cm, hoy a las 18:00")
    card = rec.confirm_card(draft, locale="es", now=NOW)
    args = card["payload"]["tool_args"]
    assert args["also"] == [{"kind": "length", "value": 68.0, "unit": "cm"},
                            {"kind": "head", "value": 43.0, "unit": "cm"}]
    back = rec.validate_args(json.loads(json.dumps(args)), now=NOW)
    assert back == draft
    assert [(p.kind, p.value, p.unit, p.also) for p in rec._parts(back)] == [
        ("weight", 7.2, "kg", ()), ("length", 68.0, "cm", ()), ("head", 43.0, "cm", ())]
    assert {p.observed_at for p in rec._parts(back)} == {draft.observed_at}
    assert rec.recorded_reply(back, None, locale="es", now=NOW) == (
        "Anotado: peso 7,2 kg, talla 68 cm, perímetro craneal 43 cm, hoy a las 18:00.")
    assert rec.recorded_reply(back, None, locale="en", now=NOW) == (
        "Noted: weight 7.2 kg, length 68 cm, head circumference 43 cm, today at 18:00.")


def test_a_single_measurement_card_carries_no_list():
    draft = rec.extract_by_rules("mide 68 cm", now=NOW)
    assert "also" not in rec.draft_args(draft)


@pytest.mark.parametrize("also", [
    [{"kind": "feed", "value": 120, "unit": "ml"}],          # not growth
    [{"kind": "weight", "value": 7.0, "unit": "kg"}],        # the card's own kind again
    [{"kind": "head", "value": 430, "unit": "cm"}],          # out of range
    [{"kind": "head", "value": 43, "unit": "kg"}],           # the wrong unit
    [{"kind": "head", "value": "43", "unit": "cm"}],         # not a number
    [{"kind": "head", "value": True, "unit": "cm"}],
    [{"kind": "length", "value": 68, "unit": "cm"}, {"kind": "length", "value": 69, "unit": "cm"}],
    [{"kind": "length", "value": 68, "unit": "cm"}, {"kind": "head", "value": 43, "unit": "cm"},
     {"kind": "head", "value": 44, "unit": "cm"}],
    [],
    "length",
    ["length"],
])
def test_a_tampered_list_of_measurements_refuses_the_whole_card(also):
    """The list comes back from the browser like the rest of the args."""
    args = rec.draft_args(rec.extract_by_rules(CHECKUP, now=NOW))
    assert rec.validate_args({**args, "also": also}, now=NOW) is None


def test_only_a_growth_card_may_carry_other_measurements():
    feed = rec.draft_args(rec.extract_by_rules("se ha tomado 150 ml", now=NOW))
    assert rec.validate_args({**feed, "also": [{"kind": "head", "value": 43, "unit": "cm"}]},
                             now=NOW) is None
    note = {"kind": "note", "value": None, "unit": None, "text": "x",
            "observed_at": NOW.isoformat(), "also": [{"kind": "head", "value": 43, "unit": "cm"}]}
    assert rec.validate_args(note, now=NOW) is None


def test_two_values_of_one_kind_are_never_split_between_a_card_and_its_list():
    """«Mide 68 cm y ayer medía 67»: yesterday is a day of its own, and which
    length goes with which day is hers to say. It was "Talla: 68 cm, ayer"."""
    draft = rec.extract_by_rules("mide 68 cm y ayer medía 67 cm", now=NOW)
    assert (draft.kind, draft.value, draft.also) == ("note", None, ())
    # With no second day the first length stands, and the repeated kind is not
    # added to the card a second time.
    twice = rec.extract_by_rules("pesa 7,2 kg, mide 68 cm, bueno, mide 69 cm", now=NOW)
    assert (twice.kind, twice.value, twice.also) == ("weight", 7.2, ())


def test_everything_she_measured_at_birth_in_one_line_sits_on_her_birthday():
    draft = rec.extract_by_rules(
        "al nacer pesó 3250 g, midió 50 cm y perímetro craneal 34,5 cm", now=NOW, born=BORN_JULY)
    assert (draft.kind, draft.value) == ("weight", 3.25)
    assert draft.also == (("length", 50.0, "cm"), ("head", 34.5, "cm"))
    assert draft.observed_at.date() == BORN_JULY and draft.timed is False
    assert rec.summary(draft, locale="es", now=NOW) == (
        "Peso: 3,25 kg · Talla: 50 cm · Perímetro craneal: 34,5 cm, el 10/07")
    french = rec.summary(draft, locale="fr", now=NOW)
    assert "Taille" in french and "Périmètre crânien" in french and french.endswith("le 10/07")


@pytest.mark.parametrize("text, expected", [
    ("talla 68 cm, PC 43", True),
    ("perímetro craneal 43 cm", True),
    ("pesa 7 kg", False),        # the route's own «pesa 7 kg» rule reads this one
    ("usa la talla 68", False),
    ("¿cuánto mide?", False),
])
def test_the_route_is_told_when_a_line_states_a_length_or_a_head(text, expected):
    assert rec.growth_reading(text) is expected


# --- the birth, noted once (Santiago, 2026-12-15, question 31) -------------------


def _at_birth(kind, value, unit, *, timed=False, hour=12):
    at = datetime.combine(BORN_JULY, time(hour, 0), tzinfo=MADRID)
    return rec.RecordDraft(kind, value, unit, at, "al nacer", timed)


def _born_line(text, now=NOW):
    return rec.extract_by_rules(text, now=now, born=BORN_JULY)


@pytest.mark.parametrize("locale, title, body", [
    ("es", "Ya está anotado", "Peso: 3,205 kg, el 10/07"),
    ("en", "Already noted", "Weight: 3.205 kg, on 10/07"),
    ("fr", "C’est déjà noté", "Poids : 3,205 kg, le 10/07"),
])
def test_a_birth_weight_she_writes_again_is_already_noted(locale, title, body):
    """The form has 3205 g and she writes it as she says it, «3,2»: the same one."""
    check = rec.against_birth(_born_line("al nacer pesó 3,2 kg"),
                              [_at_birth("weight", 3.205, "kg")], born=BORN_JULY)
    assert check.draft is None
    card = rec.noted_card(check, locale=locale, now=NOW)
    assert card["type"] == "confirm" and card["payload"]["noted"] is True
    assert card["actions"] == [] and "tool_name" not in card["payload"]
    assert card["payload"]["title"] == title
    assert card["payload"]["body"].replace(" ", " ") == body


def test_what_is_new_is_offered_and_what_was_there_is_said():
    noted = [_at_birth("weight", 3.2, "kg")]
    check = rec.against_birth(_born_line("al nacer pesó 3,2 kg y midió 50 cm"), noted,
                              born=BORN_JULY)
    card = rec.birth_confirm_card(check, locale="es", now=NOW)
    assert card["payload"]["title"] == "Ya está anotado: peso 3,2 kg. ¿Lo anoto así?"
    assert card["payload"]["body"] == "Talla: 50 cm, el 10/07"
    assert card["payload"]["tool_args"]["kind"] == "length"
    assert "also" not in card["payload"]["tool_args"]


def test_another_number_at_birth_is_a_correction_and_the_card_says_it():
    check = rec.against_birth(_born_line("al nacer pesó 3,4 kg"),
                              [_at_birth("weight", 3.2, "kg")], born=BORN_JULY)
    card = rec.birth_confirm_card(check, locale="es", now=NOW)
    assert card["payload"]["title"] == "Ahora pone peso 3,2 kg. ¿Lo anoto así?"
    assert card["payload"]["body"] == "Peso: 3,4 kg, el 10/07"


def test_a_weight_of_that_evening_is_not_the_one_at_birth():
    """Weighed again in the ward at 20:00: its own reading, in both directions."""
    evening = _at_birth("weight", 3.1, "kg", timed=True, hour=20)
    check = rec.against_birth(_born_line("al nacer pesó 3,2 kg"), [evening], born=BORN_JULY)
    assert check.draft is not None and check.same == () and check.other == ()
    now = datetime.combine(BORN_JULY, time(20, 0), tzinfo=MADRID)
    assert not rec.is_at_birth(_born_line("pesa 3,1 kg", now=now), BORN_JULY)
    # And nothing else is asked of the birth: a feed that day, a weight a week later.
    assert not rec.is_at_birth(_at_birth("feed", 30, "ml"), BORN_JULY)
    assert not rec.is_at_birth(_born_line("hace 3 semanas pesó 6,8 kg"), BORN_JULY)


@pytest.mark.parametrize("kind, written, noted, same", [
    ("weight", 3.2, 3.205, True), ("weight", 3.2, 3.2, True), ("weight", 3.21, 3.205, True),
    ("weight", 3.205, 3.2, False), ("weight", 3.0, 3.4, False), ("weight", 3.3, 3.2, False),
    ("length", 50.0, 49.5, True), ("length", 50.0, 51.0, False), ("head", 34.5, 34.0, False),
])
def test_the_same_number_at_the_precision_she_wrote_it(kind, written, noted, same):
    assert rec.same_number(written, noted, kind) is same
