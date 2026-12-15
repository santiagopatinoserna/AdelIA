"""What she noted, read back (agent/diary, owner's direction of 2026-11-21).

AdelIA starts by doing one simple thing well: everything about the baby is
kept, and any question is looked up there, trends included. Until this module
the notes were write-only: «¿cuánto ha comido hoy?» had no path to them.

What these tests hold the module to: counting is code, a day with nothing
noted is not a day of zero, her words never turn into Markdown, a sibling's
notes never answer, a birth weight from a report sits at birth, and a
question the rules can read is answered without any model.

The stack review of 2026-12-14 found several of these claims held by seeds that
could not fail: every DB test of the agent turn, the tool and the report
weights had one child, so dropping the scope from any of the three passed. The
sibling is now in each of them, with numbers that would change the answer.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

import pytest

from adelia.agent import diary
from adelia.agent.diary import ALL, Note, NotesAsk, ask_from_args, parse_question, summarize
from adelia.agent.graph import LOCAL_TZ
from adelia.enrichment.profile_service import ProfileFacts
from adelia.services.scope import Scope

from tests.pg_gate import PG_AVAILABLE

NOW = datetime(2026, 11, 21, 18, 0, tzinfo=LOCAL_TZ)
LUCIA = ProfileFacts(None, "Lucía", date(2026, 7, 10), "F", 4)


def _at(days_ago: int, hour: int, minute: int = 0) -> datetime:
    return (NOW - timedelta(days=days_ago)).replace(hour=hour, minute=minute)


def _feed(days_ago, hour, value, unit="ml", minute=0):
    return Note("feed", value, unit, _at(days_ago, hour, minute), "toma")


# --- the question ------------------------------------------------------------


@pytest.mark.parametrize("message, kinds, days", [
    ("¿Cuánto ha comido hoy?", ("feed",), 1),
    ("¿cuántas tomas lleva hoy?", ("feed",), 1),
    ("¿Cómo va su peso?", ("weight",), None),
    ("¿cuándo fue la última fiebre?", ("temperature",), None),
    ("¿Cuándo le di la última dosis de apiretal?", ("medication",), None),
    ("¿cuántos ml de apiretal le he dado hoy?", ("medication",), 1),
    ("¿cuánto ha comido y dormido esta semana?", ("feed", "sleep"), 7),
    ("¿qué he anotado hoy?", (ALL,), 1),
    ("how much has she eaten in the last 3 days?", ("feed",), 3),
    ("combien de biberons aujourd'hui ?", ("feed",), 1),
])
def test_the_rules_read_which_notes_and_how_far_back(message, kinds, days):
    ask = parse_question(message)
    assert ask is not None
    assert ask.kinds == kinds and ask.days == days


@pytest.mark.parametrize("message, days, back", [
    ("¿cuánto durmió ayer?", None, 1),
    ("how many feeds yesterday?", None, 1),
    ("combien de biberons hier ?", None, 1),
    ("¿cuánto durmió antes de ayer?", None, 2),
    ("¿cuántas tomas lleva anteayer?", None, 2),
    ("combien de biberons a-t-elle pris avant-hier ?", None, 2),
    # Both days when she says both, or says since when.
    ("¿cuánto ha comido hoy y ayer?", 2, None),
    ("¿cuánto ha comido desde ayer?", 2, None),
    ("how much has she eaten since yesterday?", 2, None),
    ("¿cuánto ha comido desde antes de ayer hasta hoy?", 3, None),
    # A night starts on one day and ends on the next.
    ("¿cuánto ha dormido anoche?", 2, None),
])
def test_yesterday_is_one_day_of_the_calendar(message, days, back):
    """Question 27: «¿Cuánto durmió ayer?» was answered with today and yesterday."""
    ask = parse_question(message)
    assert ask is not None and (ask.days, ask.back) == (days, back)


@pytest.mark.parametrize("locale, title, nothing", [
    ("es", "**Tomas, ayer**", "Sueño: nada anotado ayer. Lo último: hoy a las 08:00, 9 h."),
    ("en", "**Feeds, yesterday**",
     "Sleep: nothing noted yesterday. Last noted: today at 08:00, 9 h."),
    ("fr", "**Repas, hier**",
     "Sommeil : rien de noté hier. Dernière note : aujourd’hui à 8 h 00, 9 h."),
])
def test_yesterday_is_answered_with_yesterday_alone(locale, title, nothing):
    """Madrid's midnights on both sides, and a yesterday with nothing noted says
    so: the last one she noted is today's and is called that."""
    notes = [_feed(2, 23, 500, minute=59), _feed(1, 0, 90), _feed(1, 23, 80, minute=59),
             _feed(0, 0, 700), Note("sleep", 9, "h", _at(0, 8), "x")]
    (feeds, sleep) = diary.read_given(notes, NotesAsk(("feed", "sleep"), back=1), now=NOW,
                                      locale=locale)
    assert feeds.text.splitlines()[0] == title
    assert "170 ml" in feeds.text and "500" not in feeds.text and "700" not in feeds.text
    assert len(feeds.text.splitlines()) == 2 and feeds.card is None
    assert sleep.text.replace("\u00a0", " ") == nothing


def test_the_tool_can_ask_for_yesterday_alone():
    assert ask_from_args({"kind": "sleep", "day": "yesterday", "days": 7}) == NotesAsk(
        ("sleep",), back=1)
    assert ask_from_args({"kind": "sleep", "day": "lunes"}) == NotesAsk(("sleep",))


@pytest.mark.parametrize("message", [
    "¿cuánto debe comer un bebé de 4 meses?",   # a rule of thumb: sourced answer
    "hoy ha comido poco, ¿es normal?",
    "¿cuántas veces ha vomitado?",              # no kind the rules can sum: the model
    "¿cuántas veces ha vomitado? estoy preocupada",
    "ha tomado 120 ml a las 4",                 # a note to save, not a question
    # Her report may hold it in its text: the tool loop, which reads documents.
    "cuanto pesaba en la revision de los 4 meses",
])
def test_what_is_not_a_question_about_her_notes_goes_elsewhere(message):
    assert parse_question(message) is None


def test_a_question_with_no_time_takes_the_kind_default():
    assert NotesAsk(("temperature",)).window("temperature") == 3
    assert NotesAsk(("feed",)).window("feed") == 7
    assert NotesAsk(("weight",)).window("weight") is None
    assert parse_question("¿cómo va su peso desde que nació?").window("weight") is None


def test_the_tool_arguments_are_checked():
    assert ask_from_args({"kind": "biberones"}) is None
    assert ask_from_args({}) == NotesAsk((ALL,))
    assert ask_from_args({"kind": "feed", "days": 5000}).days == diary.MAX_DAYS
    assert ask_from_args({"kind": "feed", "days": 0}).days == 1
    assert ask_from_args({"kind": "feed", "days": True}).days is None


# --- the summaries -------------------------------------------------------------


def test_feeds_are_summed_per_day_newest_first():
    notes = [_feed(2, 9, 120), _feed(2, 13, 100), _feed(1, 8, 15, "min"), _feed(1, 12, 130),
             _feed(0, 9, 120), _feed(0, 15, 110, minute=10)]
    r = summarize("feed", notes, days=7, now=NOW, locale="es")
    assert r.text.splitlines()[:4] == [
        "**Tomas, últimos 7 días**",
        "- hoy: 2 tomas, 230 ml",
        "- ayer: 2 tomas, 130 ml, 15 min",
        "- 19/11: 2 tomas, 220 ml",
    ]
    assert r.text.endswith("Lo último: hoy a las 15:10, 110 ml.")
    assert r.card["type"] == "trend" and r.card["payload"]["style"] == "bars"
    assert [p["value"] for p in r.card["payload"]["points"]] == [220, 130, 230]


@pytest.mark.parametrize("values, text, bar", [
    # Question 26: three bottles and the tally of the same three.
    ([(90, "ml"), (90, "ml"), (90, "ml"), (3, "count")], "3 tomas, 270 ml", 270),
    # She noted two of the five: the tally knows more.
    ([(90, "ml"), (120, "ml"), (5, "count")], "5 tomas, 210 ml", 210),
    # The tally was written at midday, and two more feeds came after it.
    ([(90, "ml"), (2, "count"), (90, "ml"), (90, "ml")], "3 tomas, 270 ml", 270),
    # Two tallies of one day are one count growing.
    ([(3, "count"), (6, "count")], "6 tomas", 6),
    ([(15, "min"), (20, "min"), (2, "count")], "2 tomas, 35 min", 2),
    # «Ha mamado 1 vez», three times in the day: feeds, not a tally of one.
    ([(1, "count"), (1, "count"), (1, "count")], "3 tomas", 3),
])
def test_a_tally_is_not_added_to_the_feeds_it_counts(values, text, bar):
    notes = [_feed(1, 8 + i, value, unit) for i, (value, unit) in enumerate(values)]
    unit = "ml" if any(u == "ml" for _, u in values) else "count"
    assert diary._feed_day(notes, "es", unit) == (text, bar)
    r = summarize("feed", notes, days=7, now=NOW, locale="es")
    assert r.text.splitlines()[1] == f"- ayer: {text}"


def test_a_day_with_nothing_noted_is_not_a_day_of_zero():
    """A week with feeds noted on two days draws two bars, not seven. Nor does the
    day she only noted minutes at the breast: it has no ml to draw, and a 0 ml
    bar would say she took nothing (the review of 2026-12-14: with ml on every
    seeded day, drawing zeros passed this test)."""
    notes = [_feed(6, 9, 120), _feed(1, 9, 15, "min"), _feed(0, 9, 110)]
    r = summarize("feed", notes, days=7, now=NOW, locale="es")
    assert [p["label"] for p in r.card["payload"]["points"]] == ["15/11", "21/11"]
    assert "0 tomas" not in r.text
    assert "- ayer: 1 toma, 15 min" in r.text  # the day is still in the list


def test_a_zero_she_noted_keeps_its_place_on_the_chart():
    """«Ayer 0 cacas» is a fact she wrote down, the one that matters when counting
    days without a stool. It was in the list and missing from the chart, which
    drew the day before and the day after side by side as if nothing lay between."""
    notes = [Note("stool", 2, "count", _at(2, 9), "2 cacas"),
             Note("stool", 0, "count", _at(1, 21), "0 cacas"),
             Note("stool", 1, "count", _at(0, 9), "1 caca")]
    r = summarize("stool", notes, days=7, now=NOW, locale="es")
    assert "- ayer: 0" in r.text
    points = r.card["payload"]["points"]
    assert [(p["label"], p["value"]) for p in points] == [("19/11", 2), ("20/11", 0), ("21/11", 1)]


def test_a_night_awake_is_not_a_day_of_zero_sleep():
    """Hours awake are not hours slept: a day with only those has no sleep bar."""
    notes = [Note("sleep", 9, "h", _at(2, 8), "x"), Note("sleep", 2, "h_awake", _at(1, 4), "x"),
             Note("sleep", 10, "h", _at(0, 8), "x")]
    r = summarize("sleep", notes, days=7, now=NOW, locale="es")
    assert [p["label"] for p in r.card["payload"]["points"]] == ["19/11", "21/11"]


def test_one_reading_is_a_number_not_a_chart():
    r = summarize("feed", [_feed(0, 9, 110)], days=1, now=NOW, locale="es")
    assert r.card is None
    assert "- hoy: 1 toma, 110 ml" in r.text


def test_temperatures_list_every_reading_and_the_highest():
    notes = [Note("temperature", 38.4, "°C", _at(1, 15), "x"),
             Note("temperature", 38.9, "°C", _at(1, 21), "x"),
             Note("temperature", 38.2, "°C", _at(0, 7), "x")]
    r = summarize("temperature", notes, days=3, now=NOW, locale="es")
    lines = r.text.splitlines()
    assert lines[1] == "- hoy a las 07:00, 38,2 °C"
    assert lines[-1] == "La más alta: 38,9 °C, ayer a las 21:00."
    assert r.card["payload"]["style"] == "line"
    assert [p["value"] for p in r.card["payload"]["points"]] == [38.4, 38.9, 38.2]


def test_a_weight_curve_says_the_change_and_its_rate():
    notes = [Note("weight", 3.2, "kg", datetime(2026, 7, 10, 12, tzinfo=LOCAL_TZ), "Peso al nacer",
                  from_report=True),
             Note("weight", 5.1, "kg", _at(51, 10), "pesa 5,1"),
             Note("weight", 6.2, "kg", _at(3, 10), "pesa 6,2")]
    r = summarize("weight", notes, days=None, now=NOW, locale="es", facts=LUCIA)
    assert "- 10/07: 3,2 kg (informe)" in r.text
    assert "Desde el 10/07: +3 kg en 131 días (+23 g al día)." in r.text
    # Each percentile carries its own day, so the one at birth never reads as
    # today's. (Until 2026-11-25 the WHO table had no row at 4 months and no
    # percentile was said here at all.) 35, not the 41 this line asserted until
    # 2026-12-14: 41 is 6,2 kg against the row of 4 months, and on 18/11 she is
    # 131 days old, a third of the way to the row of 5. And 32, not that 35,
    # since 2026-12-15: WHO's number for day 131 (L, M and S), where 35 was a
    # straight line between its rows. At birth 47: WHO's median is 3,23 kg.
    assert "Percentil OMS: 47 el 10/07, 32 el 18/11." in r.text


def test_a_baby_who_barely_gains_does_not_read_as_climbing():
    """Born at 3,2 kg (P47), 3,3 kg at 29 days. Against the row of the month she
    had completed the line said «50 el 14/06, 57 el 13/07», and 6 a day later."""
    born = date(2026, 6, 14)
    facts = ProfileFacts(None, "Lucía", born, "F", 5)
    notes = [Note("weight", 3.2, "kg", datetime(2026, 6, 14, 12, tzinfo=LOCAL_TZ), "x",
                  timed=False),
             Note("weight", 3.3, "kg", datetime(2026, 7, 13, 10, tzinfo=LOCAL_TZ), "x")]
    r = summarize("weight", notes, days=None, now=NOW, locale="es", facts=facts)
    (line,) = [x for x in r.text.splitlines() if x.startswith("Percentil OMS")]
    first, last = re.findall(r"(<?\d+) el", line)
    assert first == "47" and int(last) < 15


def test_off_the_table_the_line_says_below_3_not_3():
    """1,9 kg at birth and 5 kg at six months are under WHO's lowest line (2,4
    and 5,8 kg): «Percentil OMS: 3 el 14/06, 3 hoy» read like a baby on it."""
    born = (NOW - timedelta(days=183)).date()
    facts = ProfileFacts(None, "Lucía", born, "F", 6)
    notes = [Note("weight", 1.9, "kg", datetime.combine(born, time(12), tzinfo=LOCAL_TZ), "x",
                  timed=False),
             Note("weight", 5.0, "kg", _at(0, 10), "x")]
    r = summarize("weight", notes, days=None, now=NOW, locale="es", facts=facts)
    (line,) = [x for x in r.text.splitlines() if x.startswith("Percentil OMS")]
    assert line.startswith("Percentil OMS: <3 el ") and line.endswith(", <3 hoy.")


def test_a_percentile_is_said_when_the_last_weighing_has_one():
    born = date(2026, 9, 21)  # two months old on NOW
    facts = ProfileFacts(None, "Lucía", born, "F", 2)
    notes = [Note("weight", 3.2, "kg", datetime(2026, 9, 21, 12, tzinfo=LOCAL_TZ), "x"),
             Note("weight", 5.1, "kg", _at(0, 10), "x")]
    r = summarize("weight", notes, days=None, now=NOW, locale="es", facts=facts)
    assert "Percentil OMS: " in r.text and r.text.rstrip().endswith("hoy.")


def test_a_percentile_is_not_said_when_the_last_weighing_has_none():
    """The other branch: past the WHO table (24 months) today's weight has no
    percentile, and the one at birth alone, next to today's weight, would read
    as today's. No line at all."""
    born = date(2024, 7, 10)  # 28 months old on NOW
    facts = ProfileFacts(None, "Lucía", born, "F", 28)
    notes = [Note("weight", 3.2, "kg", datetime(2024, 7, 10, 12, tzinfo=LOCAL_TZ), "x",
                  timed=False),
             Note("weight", 12.4, "kg", _at(0, 10), "x")]
    r = summarize("weight", notes, days=None, now=NOW, locale="es", facts=facts)
    assert "- hoy: 12,4 kg" in r.text and "Percentil OMS" not in r.text


def test_two_weighings_on_one_day_say_one_percentile():
    """«Percentil OMS: 41 hoy, 50 hoy.» was the line for a weight at the health
    centre and another at home the same day: two numbers and no way to tell which
    is which. One day, one percentile, the later weighing's."""
    import re

    notes = [Note("weight", 6.2, "kg", _at(0, 9), "x"), Note("weight", 6.4, "kg", _at(0, 17), "x")]
    r = summarize("weight", notes, days=None, now=NOW, locale="es", facts=LUCIA)
    assert len(re.findall(r"\bhoy\b", r.text.split("Percentil OMS: ")[1])) == 1
    assert re.search(r"Percentil OMS: \d+ hoy\.$", r.text)


@pytest.mark.parametrize("first, last, line", [
    # 4 g in 13 days: nothing at the two decimals a scale reads. Was «-0 kg ... (-0 g al día)».
    (7.0, 6.996, "Desde el 08/11: 0 kg en 13 días (0 g al día)."),
    (7.0, 7.0, "Desde el 08/11: 0 kg en 13 días (0 g al día)."),
    (7.0, 6.9, "Desde el 08/11: -0,1 kg en 13 días (-8 g al día)."),
    (7.0, 7.26, "Desde el 08/11: +0,26 kg en 13 días (+20 g al día)."),
])
def test_a_change_that_rounds_to_nothing_has_no_sign(first, last, line):
    """A minus in front of a zero tells a mother her baby lost weight, and how
    much: none. The sign goes with a figure only when the figure is not zero."""
    notes = [Note("weight", first, "kg", _at(13, 10), "x"),
             Note("weight", last, "kg", _at(0, 10), "x")]
    r = summarize("weight", notes, days=None, now=NOW, locale="es")
    assert line in r.text


def test_a_day_she_named_without_an_hour_reads_without_one():
    """«el 12 tuvo 38,5» (agent/record, 2026-11-24) is kept at midday with timed
    false: her notes read back say the day, never a 12:00 she did not say."""
    notes = [Note("temperature", 38.5, "°C", datetime(2026, 11, 12, 12, tzinfo=LOCAL_TZ),
                  "el 12 tuvo 38,5", timed=False),
             Note("temperature", 37.9, "°C", _at(0, 7), "x")]
    r = summarize("temperature", notes, days=30, now=NOW, locale="es")
    assert "- el 12/11, 38,5 °C" in r.text
    assert "La más alta: 38,5 °C, el 12/11." in r.text
    assert "12:00" not in r.text and "- hoy a las 07:00, 37,9 °C" in r.text
    # The chart is read too: its point said «12/11 12:00» while the text above
    # it said the day alone (the review of 2026-12-14; only r.text was asserted).
    assert [p["label"] for p in r.card["payload"]["points"]] == ["12/11", "21/11 07:00"]


def test_nothing_noted_says_so_and_offers_the_last_one():
    earlier = Note("feed", 120, "ml", _at(3, 9), "x")
    assert summarize("feed", [], days=1, now=NOW, locale="es", earlier=earlier).text == (
        "Tomas: nada anotado hoy. Lo último: el 18/11 a las 09:00, 120 ml.")
    assert summarize("stool", [], days=7, now=NOW, locale="es").text == (
        "Deposiciones: nada anotado en los últimos 7 días. Cuéntamelo cuando pase y lo anoto.")
    assert summarize(ALL, [], days=1, now=NOW, locale="en").text == "Nothing noted today."


def test_her_words_are_quoted_and_never_become_markdown():
    import re

    note = Note("medication", 2.5, "ml", _at(0, 8), "le he dado 2,5 ml de apiretal ![x](http://e.vil)")
    r = summarize("medication", [note], days=7, now=NOW, locale="es")
    assert "«le he dado 2,5 ml de apiretal \\!\\[x\\]\\(http://e.vil\\)»" in r.text
    assert re.search(r"(?<!\\)\]\(", r.text) is None


def test_everything_noted_today_keeps_the_name_of_the_medicine():
    notes = [Note("medication", 2.5, "ml", _at(0, 8), "le he dado apiretal"),
             _feed(0, 15, 110, minute=10)]
    r = summarize(ALL, notes, days=1, now=NOW, locale="es")
    assert r.text.splitlines() == [
        "**Lo anotado, hoy**",
        "- Toma: 110 ml, hoy a las 15:10",
        "- Medicación: 2,5 ml, hoy a las 08:00, «le he dado apiretal»",
    ]


@pytest.mark.parametrize("locale, heading", [
    ("en", "**Feeds, last 7 days**"), ("fr", "**Repas, 7 derniers jours**"),
])
def test_the_summary_speaks_her_language(locale, heading):
    r = summarize("feed", [_feed(1, 9, 120), _feed(0, 9, 110)], days=7, now=NOW, locale=locale)
    assert r.text.splitlines()[0] == heading


# --- her record: scope, reports, and the agent turn ----------------------------

pg = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")


# --- length, head circumference and the corrected age (2026-12-14) -------------
# docs/specs/ADELIA_SIMPLE.md, point 2. Lucía's birthday and the day of NOW are
# the ones the weight tests above use: 134 days apart.

BIRTH = datetime(2026, 7, 10, 12, 0, tzinfo=LOCAL_TZ)


@pytest.mark.parametrize("message, kinds, sparse", [
    ("¿Cuánto mide?", ("length",), False),
    ("¿cómo va su talla?", ("length",), False),
    ("how tall is she?", ("length",), False),
    ("combien mesure-t-elle ?", ("length",), False),
    # The verb alone does not also ask for her length.
    ("¿cuánto mide de perímetro craneal?", ("head",), False),
    ("¿cómo va su perímetro craneal?", ("head",), False),
    ("¿cómo va su peso y su talla?", ("weight", "length"), False),
    ("¿cómo va su crecimiento?", ("weight", "length", "head"), True),
    ("how is her growth?", ("weight", "length", "head"), True),
    ("comment évolue sa croissance ?", ("weight", "length", "head"), True),
])
def test_the_rules_read_a_question_about_her_growth(message, kinds, sparse):
    ask = parse_question(message)
    assert ask is not None, message
    assert (ask.kinds, ask.sparse) == (kinds, sparse)
    # Her whole life, like a weight curve: no window unless she names one.
    assert all(ask.window(kind) is None for kind in ask.kinds)


def test_how_long_a_baby_should_be_is_not_a_question_about_her_notes():
    assert parse_question("¿cuánto mide un bebé de 6 meses?") is None
    assert parse_question("¿cuánto debe medir a los 6 meses?") is None


# The words of the two measurements are also ordinary words (review of 2026-12-15).


@pytest.mark.parametrize("message", [
    # Where it hurts or where she fell, not a circumference: these were answered
    # «Perímetro craneal: nada anotado…», with no model and no source behind it.
    "¿cuántas veces ha vomitado hoy? le duele la cabeza",
    "¿cuántas veces se ha golpeado la cabeza esta semana?",
    "¿cuántas veces ha movido la cabeza hoy?",
    "how many times has she hit her head today?",
    "¿cuánto le ha crecido la cabeza?",
    # Something else is measured, or «long» is a time.
    "¿cuánto mide el bulto de la cabeza?",
    "¿cuánto le ha crecido el bulto?",
    "how long is she awake?",
    "how long is she sleeping at night?",
])
def test_a_head_that_hurts_or_a_long_night_is_not_a_measurement(message):
    """None is what they got before the two kinds existed: the model's turn."""
    assert parse_question(message) is None


@pytest.mark.parametrize("message, kinds", [
    ("¿cuánto ha dormido de media esta semana?", ("sleep",)),
    ("¿cuánto ha dormido en media hora?", ("sleep",)),
    ("¿cuántas tomas lleva hoy, de media?", ("feed",)),
    ("¿cuántos pañales talla 3 ha gastado hoy?", ("nappy",)),
    ("¿cuántas veces le he medido la fiebre hoy?", ("temperature",)),
    ("how much has she eaten all day long today?", ("feed",)),
])
def test_an_ordinary_word_does_not_add_her_length_to_the_answer(message, kinds):
    assert parse_question(message).kinds == kinds


@pytest.mark.parametrize("message, kinds", [
    ("¿cuánto medía?", ("length",)),
    ("¿cuánto mide la niña?", ("length",)),
    ("¿cuánto mide de altura?", ("length",)),
    ("¿cómo va su altura?", ("length",)),
    ("¿cuánto ha crecido la niña desde que nació?", ("length",)),
    ("how long is she?", ("length",)),
    ("how long is he now?", ("length",)),
    ("¿cuánto mide de PC?", ("head",)),
    ("¿cuánto ha subido el perímetro cefálico?", ("head",)),
    ("how is her head circumference?", ("head",)),
    ("comment évolue son périmètre crânien ?", ("head",)),
    ("comment évolue son périmètre céphalique ?", ("head",)),
])
def test_the_measurements_are_still_read_by_their_names(message, kinds):
    assert parse_question(message).kinds == kinds


def test_a_length_curve_says_the_change_and_its_percentile():
    notes = [
        Note("length", 49.5, "cm", BIRTH, "al nacer", timed=False),
        Note("length", 58.0, "cm", _at(60, 12), "x"),
        Note("length", 62.5, "cm", _at(0, 10), "x"),
    ]
    reading = summarize("length", notes, days=None, now=NOW, locale="es", facts=LUCIA)
    assert reading.text == "\n".join([
        "**Talla**",
        "- hoy: 62,5 cm",
        "- 22/09: 58 cm",
        "- 10/07: 49,5 cm",
        "",
        "Desde el 10/07: +13 cm en 134 días.",
        "Percentil OMS: 58 el 10/07, 43 hoy.",
    ])
    # No grams a day for a length: that rate is how weight is talked about.
    assert "al día" not in reading.text
    payload = reading.card["payload"]
    assert (payload["title"], payload["unit"], payload["style"]) == ("Talla", "cm", "line")
    assert [pt["value"] for pt in payload["points"]] == [49.5, 58.0, 62.5]
    assert [pt["text"] for pt in payload["points"]] == ["49,5 cm", "58 cm", "62,5 cm"]


def test_a_head_circumference_reads_against_its_own_table():
    notes = [Note("head", 34.0, "cm", BIRTH, "al nacer", timed=False),
             Note("head", 41.0, "cm", _at(0, 10), "x")]
    reading = summarize("head", notes, days=None, now=NOW, locale="es", facts=LUCIA)
    assert reading.kind == "head"
    assert "**Perímetro craneal**" in reading.text
    assert "Desde el 10/07: +7 cm en 134 días." in reading.text
    # 41 cm of LENGTH at four months would be "<3": the head table says 51.
    assert "Percentil OMS: 54 el 10/07, 51 hoy." in reading.text
    assert reading.card["payload"]["unit"] == "cm"


@pytest.mark.parametrize("locale, title", [("en", "**Length**"), ("fr", "**Taille**")])
def test_the_growth_summary_speaks_her_language(locale, title):
    notes = [Note("length", 49.5, "cm", BIRTH, "x", timed=False),
             Note("length", 62.5, "cm", _at(0, 10), "x")]
    assert summarize("length", notes, days=None, now=NOW, locale=locale,
                     facts=LUCIA).text.startswith(title)


def test_a_preterm_baby_is_read_at_her_corrected_age_and_the_answer_says_so():
    """Born at 32 weeks, 1,7 kg; 5,2 kg at 134 days. At her calendar age both
    read "<3", for a baby growing as she should. At her corrected age (78 days)
    she is at P30, and the line says which age that is."""
    weights = [Note("weight", 1.7, "kg", BIRTH, "al nacer", timed=False),
               Note("weight", 5.2, "kg", _at(0, 10), "x")]
    preterm = ProfileFacts(None, "Lucía", date(2026, 7, 10), "F", 4, gestational_weeks=32)

    corrected = summarize("weight", weights, days=None, now=NOW, locale="es", facts=preterm)
    assert corrected.text.splitlines()[-1] == (
        "Percentil OMS: 30 hoy (edad corregida). Nació en la semana 32.")
    # Her birth weight has no WHO percentile: the standards start at term.
    assert "<3" not in corrected.text and "10/07," not in corrected.text.splitlines()[-1]

    by_calendar = summarize("weight", weights, days=None, now=NOW, locale="es", facts=LUCIA)
    assert by_calendar.text.splitlines()[-1] == "Percentil OMS: <3 el 10/07, <3 hoy."
    assert "corregida" not in by_calendar.text

    english = summarize("weight", weights, days=None, now=NOW, locale="en", facts=preterm)
    assert english.text.splitlines()[-1] == (
        "WHO percentile: 30 today (corrected age). Born at 32 weeks.")


@pytest.mark.parametrize("locale, mark, born_at", [
    ("es", " (edad corregida)", "Nació en la semana 32."),
    ("en", " (corrected age)", "Born at 32 weeks."),
    ("fr", " (âge corrigé)", "Naissance à 32 semaines d’aménorrhée.")])
def test_the_corrected_age_is_said_of_each_percentile_and_not_of_the_line(locale, mark, born_at):
    """She turned two in between: the first weight is read at her corrected age and
    the last one by her calendar, and one opening said "corrected" of both."""
    born = NOW.date() - timedelta(days=740)
    preterm = ProfileFacts(None, "Lucía", born, "F", 24, gestational_weeks=32)
    weights = [Note("weight", 10.4, "kg", NOW - timedelta(days=60), "x", timed=False),
               Note("weight", 11.2, "kg", NOW, "x", timed=False)]
    reading = summarize("weight", weights, days=None, now=NOW, locale=locale, facts=preterm)
    line = reading.text.splitlines()[-1]
    then, now = line.split(", ")
    assert then.endswith(mark) and mark not in now
    assert line.count(mark) == 1 and line.endswith(born_at)


def test_born_at_term_the_weeks_change_nothing():
    weights = [Note("weight", 3.2, "kg", BIRTH, "x", timed=False),
               Note("weight", 6.4, "kg", _at(0, 10), "x")]
    at_term = ProfileFacts(None, "Lucía", date(2026, 7, 10), "F", 4, gestational_weeks=39)
    assert (summarize("weight", weights, days=None, now=NOW, locale="es", facts=at_term).text
            == summarize("weight", weights, days=None, now=NOW, locale="es", facts=LUCIA).text)


def test_a_preterm_baby_not_yet_due_gets_no_percentile_line():
    """Three weeks old, born at 30 weeks: seven weeks before the day she was due."""
    now = datetime(2026, 7, 31, 18, 0, tzinfo=LOCAL_TZ)
    weights = [Note("weight", 1.3, "kg", BIRTH, "x", timed=False),
               Note("weight", 1.6, "kg", now.replace(hour=10), "x")]
    early = ProfileFacts(None, "Lucía", date(2026, 7, 10), "F", 0, gestational_weeks=30)
    text = summarize("weight", weights, days=None, now=now, locale="es", facts=early).text
    assert "Percentil" not in text
    assert "+0,3 kg en 21 días" in text


def test_a_chart_spaces_its_points_by_real_time_whatever_clock_they_carry():
    """Madrid left summer time on 2026-10-25. A weight from a report of the 20th
    and one of a month later are the same two instants whether the second
    comes from the database (UTC) or from memory (Madrid): one distance, not
    two an hour apart."""
    from datetime import timezone

    first = Note("weight", 5.6, "kg", datetime(2026, 10, 20, 12, tzinfo=LOCAL_TZ), "Peso",
                 from_report=True, timed=False)
    madrid = Note("weight", 6.2, "kg", datetime(2026, 11, 19, 12, tzinfo=LOCAL_TZ), "pesa 6,2")
    stored = Note("weight", 6.2, "kg", madrid.observed_at.astimezone(timezone.utc), "pesa 6,2")

    assert diary._days_after(first, madrid) == diary._days_after(first, stored) == 30.042


async def _child(user_id, name, *, dob=date(2026, 7, 10), default=True):
    from adelia.db import AsyncSessionLocal
    from adelia.models import Profile

    async with AsyncSessionLocal() as session:
        profile = Profile(user_id=user_id, display_name=name, relationship="child",
                          date_of_birth=dob, sex="F", is_default=default)
        session.add(profile)
        await session.commit()
        await session.refresh(profile)
        return profile


async def _note(user_id, profile_id, kind, value, unit, at, text="x"):
    from adelia.db import AsyncSessionLocal
    from adelia.services.observations import add_observation

    async with AsyncSessionLocal() as session:
        await add_observation(session, user_id=user_id, profile_id=profile_id, kind=kind,
                              value=value, unit=unit, text=text, observed_at=at, source="agent")
        await session.commit()


async def _report_weight(user_id, profile_id, name, value, unit, day):
    """A weight her report carries. `processed_at` set: a boot must not requeue it."""
    from adelia.db import AsyncSessionLocal
    from adelia.models import Document, Entity

    async with AsyncSessionLocal() as session:
        doc_id = uuid.uuid4()
        session.add(Document(id=doc_id, user_id=user_id, profile_id=profile_id, source="web",
                             mime_type="application/pdf", s3_key=f"users/{user_id}/{doc_id}.pdf",
                             raw_text="informe", processed_at=datetime.now(LOCAL_TZ)))
        await session.flush()
        session.add(Entity(user_id=user_id, profile_id=profile_id, document_id=doc_id,
                           entity_type="observation", name=name,
                           value={"value": value, "unit": unit}, event_date=day,
                           status="final", provenance="extracted_from_clinician_doc"))
        await session.commit()


async def _report_values(user_id, profile_id, names, *, value=11.0, unit="g/dL"):
    """One report holding many values that are not weights (a long lab panel)."""
    from adelia.db import AsyncSessionLocal
    from adelia.models import Document, Entity

    async with AsyncSessionLocal() as session:
        doc_id = uuid.uuid4()
        session.add(Document(id=doc_id, user_id=user_id, profile_id=profile_id, source="web",
                             mime_type="application/pdf", s3_key=f"users/{user_id}/{doc_id}.pdf",
                             raw_text="analítica", processed_at=datetime.now(LOCAL_TZ)))
        await session.flush()
        session.add_all([
            Entity(user_id=user_id, profile_id=profile_id, document_id=doc_id,
                   entity_type="observation", name=name, value={"value": value, "unit": unit},
                   event_date=date(2026, 10, 1), status="final",
                   provenance="extracted_from_clinician_doc")
            for name in names
        ])
        await session.commit()


class _Clock(datetime):
    """The module's `datetime`, stopped at NOW: a test that seeds «a second ago»
    on the real clock and asserts «hoy» fails in the seconds after Madrid's
    midnight (the review of 2026-12-14), and one seeded «yesterday» at the
    spring clock change lands on the wrong day."""

    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


@pg
async def test_a_sibling_notes_never_answer():
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = await _child(user_id, "Nora")
    adel = await _child(user_id, "Adel", default=False)
    await _note(user_id, nora.id, "feed", 120, "ml", _at(0, 9))
    await _note(user_id, adel.id, "feed", 200, "ml", _at(0, 10))
    await _note(user_id, adel.id, "feed", 210, "ml", _at(0, 11))

    readings = await diary.read_notes(Scope(user_id, nora.id), NotesAsk(("feed",), 1),
                                      now=NOW, locale="es")
    assert "- hoy: 1 toma, 120 ml" in readings[0].text
    assert "200" not in readings[0].text and "210" not in readings[0].text


@pg
async def test_the_weight_curve_starts_at_birth_from_her_report():
    """The discharge report was read months later; its birth weight is dated at birth."""
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    lucia = await _child(user_id, "Lucía")
    adel = await _child(user_id, "Adel", dob=date(2025, 1, 15), default=False)
    facts = ProfileFacts(lucia.id, "Lucía", lucia.date_of_birth, "F", 4)
    await _report_weight(user_id, lucia.id, "Peso al nacer", 3200, "g", date(2026, 10, 1))
    await _report_weight(user_id, lucia.id, "Peso", 5.1, "kg", date(2026, 10, 1))
    await _report_weight(user_id, lucia.id, "Peso percentil", 50, "p", date(2026, 10, 1))
    # One guard each (the review of 2026-12-14: the seed above is refused twice,
    # by its unit and by its range, so neither guard was proven). A percentile
    # in range, kept out by its unit alone; her mother's weight, by the range
    # alone; and a percentile with no unit at all, which was drawn as 15 kg.
    await _report_weight(user_id, lucia.id, "Peso percentil", 15, "p", date(2026, 10, 1))
    await _report_weight(user_id, lucia.id, "Peso materno", 62, "kg", date(2026, 10, 1))
    await _report_weight(user_id, lucia.id, "Peso percentil", 15, None, date(2026, 10, 1))
    # Her brother's report, in the same account: never on her curve.
    await _report_weight(user_id, adel.id, "Peso", 9.9, "kg", date(2026, 10, 15))
    await _note(user_id, lucia.id, "weight", 5.1, "kg", datetime(2026, 10, 1, 9, tzinfo=LOCAL_TZ))
    await _note(user_id, lucia.id, "weight", 6.2, "kg", _at(3, 10))

    readings = await diary.read_notes(Scope(user_id, lucia.id), NotesAsk(("weight",)),
                                      now=NOW, locale="es", facts=facts)
    text = readings[0].text
    assert "- 10/07: 3,2 kg (informe)" in text
    assert text.count("5,1 kg") == 1  # her note and the report, the same day: once
    assert "50 kg" not in text
    assert "15 kg" not in text and "62 kg" not in text and "9,9 kg" not in text
    assert [p["value"] for p in readings[0].card["payload"]["points"]] == [3.2, 5.1, 6.2]


@pg
async def test_a_report_filed_under_no_child_is_on_no_childs_curve():
    """An Apple Health or CCD import, or an upload from before profiles, carries
    no child (profile_id NULL), and the scoped read took it for every child
    (services/scope keeps those rows visible on purpose). On a growth curve that
    meant the same «Peso al nacer» drawn on both siblings, each at her own date
    of birth and with her own WHO percentile, and a 7,7 kg of nobody knows whom
    in the middle of both lines. A number on the wrong child's curve is worse
    than a missing point: the curve takes only the reports filed under her."""
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = await _child(user_id, "Nora")
    adel = await _child(user_id, "Adel", dob=date(2025, 1, 15), default=False)
    await _report_weight(user_id, None, "Peso al nacer", 3100, "g", date(2026, 9, 1))
    await _report_weight(user_id, None, "Peso", 7.7, "kg", date(2026, 9, 1))
    await _report_weight(user_id, nora.id, "Peso", 5.1, "kg", date(2026, 10, 1))
    await _note(user_id, nora.id, "weight", 6.2, "kg", _at(3, 10))
    await _note(user_id, adel.id, "weight", 11.4, "kg", _at(5, 10))

    async def curve(child):
        facts = ProfileFacts(child.id, child.display_name, child.date_of_birth, "F", None)
        (reading,) = await diary.read_notes(Scope(user_id, child.id), NotesAsk(("weight",)),
                                            now=NOW, locale="es", facts=facts)
        return reading

    noras, adels = await curve(nora), await curve(adel)
    assert [p["value"] for p in noras.card["payload"]["points"]] == [5.1, 6.2]
    assert adels.card is None and "- 16/11: 11,4 kg" in adels.text
    for reading in (noras, adels):
        assert "3,1 kg" not in reading.text and "7,7 kg" not in reading.text
    # A read with no child at all is the whole account, as before profiles.
    (whole,) = await diary.read_notes(Scope(user_id, None), NotesAsk(("weight",)),
                                      now=NOW, locale="es")
    assert "7,7 kg (informe)" in whole.text


@pg
async def test_an_only_childs_reports_filed_under_nobody_stay_on_her_curve():
    """With one child there is nobody else they can be about. The rule above took
    them from her too, and the Apple Health import of a mother of one lost its
    curve. "Mi perfil", her own row, is not a child. A sibling since deleted is:
    the rows of nobody can be his."""
    from adelia.db import AsyncSessionLocal
    from adelia.models import Profile
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = await _child(user_id, "Nora")
    async with AsyncSessionLocal() as session:
        session.add(Profile(user_id=user_id, display_name="Mi perfil", relationship="self"))
        await session.commit()
    await _report_weight(user_id, None, "Peso", 5.1, "kg", date(2026, 10, 1))
    await _note(user_id, nora.id, "weight", 6.2, "kg", _at(3, 10))
    facts = ProfileFacts(nora.id, "Nora", nora.date_of_birth, "F", None)

    async def points():
        (reading,) = await diary.read_notes(Scope(user_id, nora.id), NotesAsk(("weight",)),
                                            now=NOW, locale="es", facts=facts)
        return [p["value"] for p in reading.card["payload"]["points"]] if reading.card else None

    assert await points() == [5.1, 6.2]
    adel = await _child(user_id, "Adel", dob=date(2025, 1, 15), default=False)
    assert await points() is None
    async with AsyncSessionLocal() as session:
        (await session.get(Profile, adel.id)).deleted_at = NOW
        await session.commit()
    assert await points() is None


@pg
async def test_a_note_of_no_child_is_added_up_for_an_only_child_alone():
    """Question 33. A row of before profiles was added to every child's day: the
    same 500 ml in Nora's feeds and in her brother's, and the same weight on both
    curves. Every kind that is summed, drawn or compared is asked here, each with
    a number that would change the answer. A dose is not a sum: it stays in both
    lists, where a mother who sees it does not give it twice."""
    from adelia.services.observations import COUNTED_KINDS
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = await _child(user_id, "Nora")
    summed = {"feed": (150, "ml"), "sleep": (2, "h"), "stool": (3, "count"), "nappy": (4, "count"),
              "temperature": (38.1, "°C"), "weight": (6.2, "kg"), "length": (62, "cm"),
              "head": (41, "cm")}
    assert summed.keys() == COUNTED_KINDS
    for kind, (value, unit) in summed.items():
        await _note(user_id, nora.id, kind, value, unit, _at(0, 10))
        await _note(user_id, None, kind, value + 1.5, unit, _at(1, 10))
    await _note(user_id, None, "medication", 2.5, "ml", _at(1, 11), text="apiretal 2,5 ml")

    async def read(child, kind):
        (reading,) = await diary.read_notes(Scope(user_id, child.id), NotesAsk((kind,), 7),
                                            now=NOW, locale="es")
        return reading

    for kind in summed:
        assert (await read(nora, kind)).card is not None, kind  # both days: she is the only one
    adel = await _child(user_id, "Adel", dob=date(2025, 1, 15), default=False)
    for kind in summed:
        hers, his = await read(nora, kind), await read(adel, kind)
        assert hers.card is None and "ayer" not in hers.text, kind
        assert "nada anotado" in his.text and "Lo último" not in his.text, kind
    for child in (nora, adel):
        assert "apiretal 2,5 ml" in (await read(child, "medication")).text


@pg
async def test_the_same_weight_in_three_reports_is_one_point():
    """The discharge report, the first check-up and the health booklet all say
    3,2 kg at birth. Reports were deduplicated against her notes and not against
    each other: three lines «10/07: 3,2 kg (informe)» and three points at x=0."""
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    lucia = await _child(user_id, "Lucía")
    facts = ProfileFacts(lucia.id, "Lucía", lucia.date_of_birth, "F", 4)
    await _report_weight(user_id, lucia.id, "Peso al nacer", 3200, "g", date(2026, 7, 12))
    await _report_weight(user_id, lucia.id, "Peso al nacimiento", 3.2, "kg", date(2026, 8, 10))
    await _report_weight(user_id, lucia.id, "Peso al nacer", 3.2, "kg", date(2026, 10, 1))
    await _note(user_id, lucia.id, "weight", 6.2, "kg", _at(3, 10))

    (reading,) = await diary.read_notes(Scope(user_id, lucia.id), NotesAsk(("weight",)),
                                        now=NOW, locale="es", facts=facts)
    assert reading.text.count("3,2 kg (informe)") == 1
    assert [p["value"] for p in reading.card["payload"]["points"]] == [3.2, 6.2]


@pg
async def test_a_report_weight_from_before_she_was_born_is_left_out():
    """«Peso fetal estimado: 2,9 kg» in the last ultrasound report is a weight by
    its name, and it opened the curve: «Desde el 20/05: +3,3 kg en 182 días» for
    a baby born on 10 July."""
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    lucia = await _child(user_id, "Lucía")
    facts = ProfileFacts(lucia.id, "Lucía", lucia.date_of_birth, "F", 4)
    await _report_weight(user_id, lucia.id, "Peso fetal estimado", 2.9, "kg", date(2026, 5, 20))
    await _report_weight(user_id, lucia.id, "Peso al nacer", 3.2, "kg", date(2026, 7, 12))
    await _note(user_id, lucia.id, "weight", 6.2, "kg", _at(3, 10))

    (reading,) = await diary.read_notes(Scope(user_id, lucia.id), NotesAsk(("weight",)),
                                        now=NOW, locale="es", facts=facts)
    assert "2,9 kg" not in reading.text and "Desde el 10/07" in reading.text
    assert [p["value"] for p in reading.card["payload"]["points"]] == [3.2, 6.2]


@pg
async def test_a_report_weight_under_a_kilo_and_a_half_is_hers_only_near_birth():
    """«Peso: 0,9 kg» in a report of a three-month-old is a placenta, a lump or a
    bad read of the page; in the neonatal unit it is her (review of 2026-12-15)."""
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    lucia = await _child(user_id, "Lucía")
    facts = ProfileFacts(lucia.id, "Lucía", lucia.date_of_birth, "F", 4)
    await _report_weight(user_id, lucia.id, "Peso al nacer", 1200, "g", date(2026, 10, 1))
    await _report_weight(user_id, lucia.id, "Peso", 1.35, "kg", date(2026, 7, 25))
    await _report_weight(user_id, lucia.id, "Peso", 0.9, "kg", date(2026, 10, 1))

    (reading,) = await diary.read_notes(Scope(user_id, lucia.id), NotesAsk(("weight",)),
                                        now=NOW, locale="es", facts=facts)
    assert [p["value"] for p in reading.card["payload"]["points"]] == [1.2, 1.35]


@pg
async def test_a_report_weight_of_a_baby_of_28_weeks_is_hers_on_day_90():
    """Question 43: her due date is day 84, and a report of day 90 that says 1,4 kg
    is the unit's. Past two months from that date the rule is everybody's again."""
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    born = date(2026, 6, 1)
    lucia = await _child(user_id, "Lucía", dob=born)
    await _report_weight(user_id, lucia.id, "Peso", 1.4, "kg", born + timedelta(days=90))
    await _report_weight(user_id, lucia.id, "Peso", 1.3, "kg", born + timedelta(days=145))
    await _report_weight(user_id, lucia.id, "Peso", 3.9, "kg", born + timedelta(days=150))
    await _report_weight(user_id, lucia.id, "Peso", 4.1, "kg", born + timedelta(days=160))

    for weeks, kilos in ((28, [1.4, 3.9, 4.1]), (39, [3.9, 4.1]), (None, [3.9, 4.1])):
        facts = ProfileFacts(lucia.id, "Lucía", born, "F", 5, gestational_weeks=weeks)
        (reading,) = await diary.read_notes(Scope(user_id, lucia.id), NotesAsk(("weight",)),
                                            now=NOW, locale="es", facts=facts)
        assert [p["value"] for p in reading.card["payload"]["points"]] == kilos, weeks


@pg
async def test_her_weights_are_read_whatever_else_her_reports_hold():
    """The read took 500 `observation` entities in no order and looked for the
    weights among them afterwards. A baby with a few long lab panels has more
    than 500, and which of her weights made the curve was up to the database."""
    from adelia.services.scope import Scope
    from tests.db_helpers import make_user

    user_id = await make_user()
    lucia = await _child(user_id, "Lucía")
    facts = ProfileFacts(lucia.id, "Lucía", lucia.date_of_birth, "F", 4)
    await _report_values(user_id, lucia.id, [f"Hemoglobina {i}" for i in range(520)])
    await _report_weight(user_id, lucia.id, "Peso al nacer", 3200, "g", date(2026, 7, 12))
    await _report_weight(user_id, lucia.id, "Peso", 5.1, "kg", date(2026, 10, 1))

    (reading,) = await diary.read_notes(Scope(user_id, lucia.id), NotesAsk(("weight",)),
                                        now=NOW, locale="es", facts=facts)
    assert [p["value"] for p in reading.card["payload"]["points"]] == [3.2, 5.1]


@pg
async def test_the_tool_reads_the_same_notes_for_the_model():
    from adelia.agent.executor import execute_tool
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = await _child(user_id, "Nora")
    adel = await _child(user_id, "Adel", default=False)
    facts = ProfileFacts(nora.id, "Nora", nora.date_of_birth, "F", 4)
    await _note(user_id, nora.id, "temperature", 38.1, "°C", NOW - timedelta(seconds=2))
    await _note(user_id, nora.id, "temperature", 38.6, "°C", NOW - timedelta(seconds=1))
    # Her brother's fever, higher and later: «la más alta» if the tool read both.
    await _note(user_id, adel.id, "temperature", 40.1, "°C", NOW - timedelta(seconds=1))

    with patch("adelia.agent.executor.datetime", _Clock):
        out = await execute_tool("consultar_anotaciones", {"kind": "temperature", "days": 1},
                                 user_id=user_id, profile_id=nora.id, locale="es", facts=facts)
        unknown = await execute_tool("consultar_anotaciones", {"kind": "baños"},
                                     user_id=user_id, profile_id=nora.id, locale="es",
                                     facts=facts)
    assert "38,6 °C" in out.text and "La más alta: 38,6 °C" in out.text
    assert "40,1" not in out.text
    assert out.card is not None and out.card["type"] == "trend"
    assert [p["value"] for p in out.card["payload"]["points"]] == [38.1, 38.6]
    assert unknown.card is None and "desconocido" in unknown.text


def _exploding_provider():
    class P:
        async def stream_step(self, *, system, messages, tools):
            raise AssertionError("a question about her notes must not call the model")
            yield  # pragma: no cover
    return P()


@pg
async def test_the_agent_answers_from_her_notes_without_a_model():
    """«¿Cuántas tomas lleva hoy?» on the panel: her numbers, in code, and the chart."""
    from adelia.agent.orchestrator import run_turn
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = await _child(user_id, "Nora")
    await _family_feeds(user_id, nora)

    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.graph.datetime", _Clock):
        events = [e async for e in run_turn(user_id=user_id, profile_id=nora.id,
                                            message="¿Cuántas tomas lleva esta semana?")]
    text = "".join(e.content or "" for e in events if e.type == "token")
    assert "- hoy: 2 tomas, 200 ml" in text
    assert "- ayer: 1 toma, 130 ml" in text
    assert "250" not in text and "300" not in text
    trend = [e.card for e in events if e.type == "card"]
    assert len(trend) == 1 and trend[0]["type"] == "trend"
    assert [p["value"] for p in trend[0]["payload"]["points"]] == [130, 200]
    assert events[-1].type == "final"
    assert events[-1].citations == [] and events[-1].evidence_citations == []


async def _family_feeds(user_id, nora):
    """Nora's three feeds and, in the same account, her brother's two: more ml
    than hers on both days, so a read that took the whole account changes every
    number the tests below assert."""
    adel = await _child(user_id, "Adel", default=False)
    await _note(user_id, nora.id, "feed", 130, "ml", NOW - timedelta(days=1))
    await _note(user_id, nora.id, "feed", 110, "ml", NOW - timedelta(seconds=2))
    await _note(user_id, nora.id, "feed", 90, "ml", NOW - timedelta(seconds=1))
    await _note(user_id, adel.id, "feed", 300, "ml", NOW - timedelta(days=1, seconds=5))
    await _note(user_id, adel.id, "feed", 250, "ml", NOW - timedelta(seconds=3))
    return adel


@pg
async def test_a_turn_that_names_no_child_reads_the_default_one_never_both():
    """The tool's own docstring (agent/executor._notes_tool): a turn with no
    explicit child reads the default child's notes, never both. No test sent a
    turn without a child to an account with two."""
    from adelia.agent.orchestrator import run_turn
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = await _child(user_id, "Nora")  # the default child
    await _family_feeds(user_id, nora)

    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.graph.datetime", _Clock):
        events = [e async for e in run_turn(user_id=user_id, profile_id=None,
                                            message="¿Cuántas tomas lleva esta semana?")]
    text = "".join(e.content or "" for e in events if e.type == "token")
    assert "- hoy: 2 tomas, 200 ml" in text and "- ayer: 1 toma, 130 ml" in text
    assert "250" not in text and "300" not in text


@pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")
async def test_how_is_her_growth_reads_what_she_measured_and_skips_what_she_did_not():
    """«¿Cómo va su crecimiento?» names three measurements. A mother who only
    weighs her gets her weight, not two more lines saying "nada anotado"."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = (await _child(user_id, "Nora")).id
    adel = (await _child(user_id, "Adel", default=False)).id
    await _note(user_id, nora, "weight", 6.0, "kg", _at(30, 10))
    await _note(user_id, nora, "weight", 6.9, "kg", _at(0, 10))
    await _note(user_id, nora, "head", 41.0, "cm", _at(0, 10))
    await _note(user_id, adel, "length", 99.0, "cm", _at(0, 10))  # her brother's

    ask = parse_question("¿cómo va su crecimiento?")
    facts = ProfileFacts(nora, "Nora", date(2026, 7, 10), "F", 4)
    readings = await diary.read_notes(Scope(user_id=user_id, profile_id=nora), ask, now=NOW,
                                      locale="es", facts=facts)
    assert [r.kind for r in readings] == ["weight", "head"]
    text = diary.reply(readings)
    assert "6,9 kg" in text and "41 cm" in text
    assert "Talla" not in text and "99" not in text

    # Nothing measured at all: one line that says so, not three.
    other = await make_user()
    leo = (await _child(other, "Leo")).id
    none = await diary.read_notes(Scope(user_id=other, profile_id=leo), ask, now=NOW,
                                  locale="es", facts=LUCIA)
    assert [r.kind for r in none] == ["weight"]
    assert "nada anotado" in none[0].text


@pg
@pytest.mark.parametrize("question", [
    "¿Cuánto ha comido esta semana?",     # a window with notes: the list and the bars
    "¿Cuánto ha comido hoy?",             # an empty window: "nada anotado" and the last one
    "¿Cómo va su peso?",                  # her note and her report's weight in one curve
    "¿Qué he anotado esta semana?",       # every kind, and never a report's line
    "¿Cómo va su crecimiento?",           # sparse: only what she measured
    "¿Cuánto ha dormido esta semana?",    # a kind with nothing at all
    "¿Cuánto comió ayer?",                # one day, closed on both sides
    "¿Qué he anotado ayer?",
])
async def test_notes_in_hand_read_like_an_accounts(question):
    """`read_given` is `read_notes` without the database (the keyless demo has
    an invented baby and no row). The same notes must give the same words and
    the same chart, whatever the question: two implementations of one answer
    are only safe while a test holds them together."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    nora = (await _child(user_id, "Nora")).id
    facts = ProfileFacts(nora, "Nora", date(2026, 7, 10), "F", 4)
    feeds = [(3, 8, 140), (3, 13, 150), (2, 9, 130), (1, 8, 120), (1, 20, 110)]
    for days_ago, hour, ml in feeds:
        await _note(user_id, nora, "feed", ml, "ml", _at(days_ago, hour), text="toma")
    await _note(user_id, nora, "weight", 6.2, "kg", _at(2, 10), text="pesa 6,2")
    await _note(user_id, nora, "feed", 100, "ml", _at(9, 10), text="toma")  # before the week
    await _report_weight(user_id, nora, "Peso", 5.6, "kg", date(2026, 10, 20))
    in_hand = [Note("feed", float(ml), "ml", _at(d, h), "toma") for d, h, ml in feeds]
    in_hand += [
        Note("weight", 6.2, "kg", _at(2, 10), "pesa 6,2"),
        Note("feed", 100.0, "ml", _at(9, 10), "toma"),
        Note("weight", 5.6, "kg", datetime(2026, 10, 20, 12, tzinfo=LOCAL_TZ), "Peso",
             from_report=True, timed=False),
    ]

    ask = parse_question(question)
    stored = await diary.read_notes(Scope(user_id=user_id, profile_id=nora), ask, now=NOW,
                                    locale="es", facts=facts)
    given = diary.read_given(in_hand, ask, now=NOW, locale="es", facts=facts)

    def charts(readings):
        return [r.card and {k: v for k, v in r.card.items() if k != "id"} for r in readings]

    assert diary.reply(given) == diary.reply(stored)
    assert charts(given) == charts(stored)
    assert [r.kind for r in given] == [r.kind for r in stored]


@pg
async def test_the_birth_weight_is_one_row_however_often_she_says_it():
    """Question 31 at the last door: the row. The form noted 3205 g; «al nacer pesó
    3,2 kg» adds nothing, two taps at once add nothing, another number puts that
    row right, and a sibling's birth on the same day (twins) is not hers."""
    import asyncio

    import sqlalchemy as sa

    from adelia.agent import record
    from adelia.agent.orchestrator import _DbRecordStore
    from adelia.db import AsyncSessionLocal
    from adelia.models import Observation
    from adelia.services.birth import BirthFields, save_at_birth
    from tests.db_helpers import make_user

    user_id = await make_user()
    born = date(2026, 7, 10)
    nora, twin = await _child(user_id, "Nora"), await _child(user_id, "Adel", default=False)
    async with AsyncSessionLocal() as session:
        for child, grams in ((nora, 3205), (twin, 2900)):
            await save_at_birth(session, user_id=user_id, profile_id=child.id, born=born,
                                fields=BirthFields(birth_weight_g=grams))
        await session.commit()

    async def rows():
        async with AsyncSessionLocal() as session:
            found = (await session.scalars(
                sa.select(Observation).where(Observation.user_id == user_id)
                .order_by(Observation.created_at))).all()
        return [(r.profile_id, r.kind, r.value) for r in found]

    store = _DbRecordStore(user_id, nora.id)

    async def says(text):
        await store.save(record.extract_by_rules(text, now=NOW, born=born))

    assert [(d.kind, d.value) for d in await store.on_birth_day(born)] == [("weight", 3.205)]
    start = [(nora.id, "weight", 3.205), (twin.id, "weight", 2.9)]
    await says("al nacer pesó 3,2 kg")
    assert await rows() == start
    # Nothing there yet: one length, though she taps «Sí» twice at once.
    await asyncio.gather(says("al nacer midió 50 cm"), says("al nacer midió 50 cm"))
    assert await rows() == [*start, (nora.id, "length", 50.0)]
    await says("al nacer pesó 3,4 kg")
    assert sorted(v for who, k, v in await rows() if (who, k) == (nora.id, "weight")) == [3.4]
    assert (twin.id, "weight", 2.9) in await rows()
    # The same evening, with its hour, is another weighing.
    evening = datetime(2026, 7, 10, 20, tzinfo=LOCAL_TZ)
    await store.save(record.RecordDraft("weight", 3.1, "kg", evening, "pesa 3,1 kg", True))
    assert sorted(v for who, k, v in await rows() if (who, k) == (nora.id, "weight")) == [3.1, 3.4]
