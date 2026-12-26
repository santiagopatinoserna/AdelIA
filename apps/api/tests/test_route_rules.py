"""The deterministic layer of the `route` node (docs/specs/AGENT_GRAPH.md).

Rules are free, instant and testable one by one. They decide only when the
message is unambiguous and return None otherwise, so the model is consulted
for the hard cases and never for the easy ones. The one promise that matters
most: a rule may send a message to the model, but it may never send a mother
who is reporting a symptom or asking for help to `other`.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from adelia.agent import diary
from adelia.agent.route import RouteDecision, route_by_rules
from adelia.enrichment.profile_service import ProfileFacts

KNOWN_AGE = ProfileFacts(None, "Lucía", None, "F", 6)
NO_AGE = ProfileFacts(None, None, None, None, None)


def test_a_decision_rejects_an_unknown_intent():
    with pytest.raises(ValidationError):
        RouteDecision(intent="chitchat", confidence=0.9, missing=[], via="rule")


def test_a_decision_defaults_to_nothing_missing():
    d = RouteDecision(intent="plan", confidence=1.0, via="rule")
    assert d.missing == []


# --- record: number + unit + past tense, only with an account ----------------


@pytest.mark.parametrize("message", [
    "hoy ha tenido 37,8",
    "ha dormido 3 h seguidas esta noche",
    "se ha tomado 120 ml a las 4",
    "a dormi 3 h cette nuit",
    "had 2 bottles of 150 ml today",
])
def test_a_reported_measurement_with_an_account_is_a_record(message):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None
    assert d.intent == "record" and d.via == "rule"


def test_the_same_report_without_an_account_is_a_plan():
    """The demo cannot write anything, so there is nothing to record."""
    d = route_by_rules("hoy ha tenido 37,8", locale="es", has_account=False, facts=None)
    assert d is not None and d.intent == "plan"


def test_a_report_that_asks_a_question_is_not_a_record():
    """"ha tenido 37,8, ¿qué hago?" is a worry, not a diary line."""
    d = route_by_rules("ha tenido 37,8 y esta muy llorona que hago", locale="es",
                       has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "plan"


@pytest.mark.parametrize("message", [
    "al nacer pesó 3,2 kg",
    "a los 2 meses pesaba 5,1 kg",
    "el 12 de octubre pesó 7,1 kg",
    "hace 3 semanas pesó 6,8 kg",
    "anteayer se tomó 150 ml",
    "at birth she weighed 3.2 kg",
    "à la naissance il pesait 3,2 kg",
])
def test_a_reading_with_its_own_day_is_a_record(message):
    """Her record from birth (agent/record, 2026-11-24): a past day is told in the
    preterite («pesó», «tomó»), which the compound-past rule does not read, so
    these went to the classifier and, with it down, nowhere."""
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "record" and d.via == "rule", message


@pytest.mark.parametrize("message, intent", [
    ("¿es normal que al nacer pesara 3,2 kg?", "question"),
    ("¿cuánto debería pesar a los 2 meses?", "question"),
])
def test_a_day_in_a_question_does_not_make_it_a_record(message, intent):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == intent


def test_a_dated_reading_with_a_worry_is_not_a_record():
    d = route_by_rules("al nacer pesó 2 kg y me preocupa", locale="es", has_account=True,
                       facts=KNOWN_AGE)
    assert d is None or d.intent != "record"


# --- track: the child's own data, only with an account ----------------------


@pytest.mark.parametrize("message", [
    "en que percentil esta de peso",
    "que vacunas le tocan ahora",
    "que ponia en el ultimo informe del pediatra",
    "como salio la analitica de hierro",
    "what vaccines are due for her",
    "quels vaccins lui restent a faire",
])
def test_a_question_about_her_own_child_data_is_track(message):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "track" and d.via == "rule"


def test_without_an_account_there_is_no_record_to_track_so_it_is_a_question():
    d = route_by_rules("que vacunas le tocan ahora", locale="es", has_account=False, facts=None)
    assert d is not None and d.intent == "question"


# --- track: what she noted, asked back (2026-11-21) ---------------------------
#
# Before, every one of these went to the classifier, and the apiretal one to
# the guidelines by rule. Her answer is in her notes (agent/diary).


@pytest.mark.parametrize("message", [
    "¿Cuánto ha comido hoy?",
    "cuantas tomas lleva hoy",
    "¿Cuántos biberones ha tomado esta semana?",
    "¿Cómo va su peso?",
    "¿cuánto pesa?",
    "¿cuándo fue la última fiebre?",
    "¿Cuándo le di la última dosis de apiretal?",
    "¿cuántos ml de apiretal le he dado hoy?",
    "¿cuánto durmió ayer?",
    "a qué hora tomó el último biberón",
    "q he anotado hoy",
    "how much has she eaten today?",
    "when was her last feed?",
    "how is her weight going?",
    "combien de biberons aujourd'hui ?",
    "comment évolue son poids ?",
    "quand a-t-il mangé la dernière fois ?",
    # «my baby» and «mon bébé»: a catalog cannot say «she» or «il» of a child
    # whose sex it does not know, and these went to the classifier.
    "How much has my baby eaten this week?",
    "How is my baby's weight going?",
    "How is my baby’s weight going?",
    "how many bottles did the baby have yesterday?",
    "Combien mon bébé a-t-il mangé cette semaine ?",
    "combien de biberons mon bébé a-t-il pris hier ?",
])
def test_a_question_about_what_she_noted_is_track(message):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "track" and d.via == "rule"


def test_without_an_account_a_question_about_notes_is_a_question():
    d = route_by_rules("¿cuánto ha comido hoy?", locale="es", has_account=False, facts=None)
    assert d is not None and d.intent == "question"


@pytest.mark.parametrize("message", [
    # A rule of thumb keeps its sourced answer.
    "¿cuánto debe comer un bebé de 4 meses?",
    "¿cuánto pesa un bebé de 6 meses?",
    "hoy ha comido poco, ¿es normal?",
    "¿cuántos ml toma un bebé de 2 meses?",
    "how much should a 3 month old eat?",
    "how much should my baby eat?",
    "combien de biberons doit boire un bébé de 3 mois ?",
    "combien mon bébé doit-il manger ?",
    "combien un bébé de 3 mois a-t-il besoin de dormir ?",
    # A worry keeps the plan.
    "¿cuántas veces ha vomitado? estoy preocupada",
    "no ha comido nada desde ayer y está muy decaída, qué hago",
])
def test_a_rule_of_thumb_or_a_worry_is_not_her_notes(message):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is None or d.intent != "track"


# --- plan: she wants to know what to do --------------------------------------


@pytest.mark.parametrize("message", [
    "tiene mocos y tose por la noche que hago",
    "lleva tres dias sin hacer caca y me preocupa",
    "no para de llorar por las tardes y no se que hacer",
    "elle a le nez bouche, que faire",
    "she keeps spitting up after every feed, what should I do",
])
def test_a_worry_with_a_request_for_action_is_a_plan(message):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "plan" and d.via == "rule"


# --- question: a fact or a short explanation, no symptom to act on -----------


@pytest.mark.parametrize("message", [
    "es normal que regurgite despues de cada toma",
    "a que edad empiezan a gatear",
    "cuando se le puede dar agua",
    "que es la dermatitis del panal",
    "is it normal that she sneezes a lot",
    "a quel age commencent ils a marcher",
])
def test_a_request_for_a_fact_is_a_question(message):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "question" and d.via == "rule"


def test_es_normal_que_with_a_worry_is_not_a_bare_question():
    """The rules must not decide; worry plus fact-shape goes to the model."""
    d = route_by_rules("es normal que lleve 3 dias con fiebre? estoy muy preocupada",
                       locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is None or d.intent != "question"


# --- other: out of scope ------------------------------------------------------


@pytest.mark.parametrize("message", [
    "me duele la cabeza desde ayer que me tomo",
    "mi marido tiene fiebre y tos",
    "mi perro vomita desde ayer",
    "que tiempo va a hacer manana en madrid",
    "cuentame un chiste",
])
def test_an_adult_a_pet_the_weather_or_a_joke_is_other(message):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "other"


def test_the_mother_mentioning_herself_while_asking_about_the_baby_is_not_other():
    d = route_by_rules("estoy agotada, el bebe no duerme mas de 2 horas seguidas que hago",
                       locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is None or d.intent != "other"


# --- clarify: the age changes the answer and nobody knows it ----------------


@pytest.mark.parametrize("message", [
    "tiene fiebre que hago",
    "cuantos ml tiene que tomar en cada biberon",
    "cuantas horas deberia dormir",
])
def test_age_dependent_questions_without_an_age_ask_for_it(message):
    d = route_by_rules(message, locale="es", has_account=False, facts=None)
    assert d is not None and d.intent == "clarify" and d.missing == ["age"]


# The messages below carry a thermometer reading since build step 3: a fever
# reported WITHOUT one now asks for the reading (tests/test_agent_clarify.py),
# which is a different question from the age these two tests are about.


def test_an_age_in_the_message_is_enough():
    d = route_by_rules("mi bebe de 4 meses tiene 38,5 de fiebre que hago", locale="es",
                       has_account=False, facts=None)
    assert d is not None and d.intent == "plan"


def test_an_age_in_the_profile_is_enough():
    d = route_by_rules("tiene 38,5 de fiebre que hago", locale="es", has_account=True,
                       facts=KNOWN_AGE)
    assert d is not None and d.intent == "plan"


def test_a_record_does_not_need_the_age():
    d = route_by_rules("hoy ha tenido 37,8", locale="es", has_account=True, facts=NO_AGE)
    assert d is not None and d.intent == "record"


def test_the_rules_abstain_when_nothing_matches():
    assert route_by_rules("hola", locale="es", has_account=True, facts=KNOWN_AGE) is None
    assert route_by_rules("   ", locale="es", has_account=True, facts=KNOWN_AGE) is None


# --- her shorthand, a vague worry, the fallback (battery, 2026-11-11) ---------------
#
# The conversation battery found the rules did not read how a mother in a hurry
# writes: «q hago» was not «qué hago», so «ha vomitado 3 veces esta mañana q hago»
# became a diary line to note. Common Spanish chat shorthand is read as the word.

from adelia.agent.route import fallback_intent  # noqa: E402


@pytest.mark.parametrize("message", [
    "ha vomitado 3 veces esta mañana q hago",
    "y q hago si sube mas",
    "ke hago le ha subido a 38,6",
])
def test_q_hago_is_que_hago(message):
    d = route_by_rules(message, has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "plan"


@pytest.mark.parametrize("message", [
    "es normal q tenga fiebre despues de la vacuna",
    "xq se despierta tanto por la noche",
    "pq no quiere el biberon",
    "cuanto tiene que dormir de dia a esta edad",
    "cuanto deberia comer a esta edad",
    "se despierta 4 veces es normal",
    "is that normal",
])
def test_a_fact_or_a_why_in_her_shorthand_is_a_question(message):
    d = route_by_rules(message, has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "question"


def test_porque_inside_a_statement_is_not_a_why_question():
    d = route_by_rules("no come xq le duelen los dientes", has_account=True, facts=KNOWN_AGE)
    assert d is None or d.intent != "question"


def test_shorthand_is_read_only_as_a_whole_word():
    d = route_by_rules("ha tomado 120 ml de leche de vaca", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "record"


@pytest.mark.parametrize("message", [
    "le pasa algo raro",
    "no sé qué le pasa",
    "no se q le pasa a mi bebe",
    "something is wrong with her",
    "je ne sais pas ce qu'il a",
])
def test_something_is_wrong_with_no_symptom_asks_how_he_is(message):
    """AGENT_GRAPH.md, `clarify`: «le pasa algo» sin síntoma. The battery's «le pasa
    algo raro» was searched, found nothing and refused."""
    d = route_by_rules(message, has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "clarify"
    assert d.missing == ["symptom"]


def test_something_is_wrong_with_a_symptom_is_not_the_vague_question():
    d = route_by_rules("no se que le pasa, tiene mocos y tose mucho desde hace 3 dias",
                       has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "plan"


@pytest.mark.parametrize("message", [
    "is it ok to give him water", "can she sleep on her tummy",
    "se puede dar agua a un bebe", "cuantas cucharadas de cereales",
    "est-ce qu'il peut manger du fromage",
])
def test_with_the_classifier_down_a_plain_question_takes_the_short_answer(message):
    assert fallback_intent(message) == "question"


@pytest.mark.parametrize("message", [
    "tiene mocos desde ayer", "hola, una cosa", "le puedo dar paracetamol?",
    "is it ok that he cries so much", "llora mucho y no se que hacer",
])
def test_with_the_classifier_down_anything_else_takes_the_plan(message):
    """Decision 1 of AGENT_GRAPH.md: what nobody could place gets the path with
    the most safeguards. Only a plain question with no symptom, worry or drug is
    a short answer."""
    assert fallback_intent(message) == "plan"


def test_night_wakings_depend_on_the_age_so_without_it_she_is_asked():
    """tests/data/routing_es.json: «se despierta mucho por la noche es normal» with
    no age is `clarify`. Reading «es normal» at the end must not answer it blind."""
    d = route_by_rules("se despierta mucho por la noche es normal", facts=NO_AGE)
    assert d is not None and d.intent == "clarify" and d.missing == ["age"]
    d = route_by_rules("se despierta mucho por la noche es normal", facts=KNOWN_AGE)
    assert d is not None and d.intent == "question"


@pytest.mark.parametrize("message", ["no tiene fiebre", "sin fiebre pero vomita",
                                     "she doesn't have a fever", "il n'a pas de fièvre"])
def test_saying_there_is_no_fever_is_not_asked_for_the_thermometer(message):
    """«no tiene fiebre» after vomiting (the battery) was asked «¿Cuánto ha marcado el
    termómetro?»: the fever-report rule read the fever and not the «no»."""
    d = route_by_rules(message, has_account=True, facts=KNOWN_AGE)
    assert d is None or d.missing != ["temperature"]


@pytest.mark.parametrize("message", ["hoy pesa 8,4 kg", "ya mide 72 cm", "pesa 9 kilos",
                                     "she weighs 7.2 kg", "il pèse 8 kg"])
def test_a_weight_or_a_length_in_the_present_is_a_diary_line(message):
    d = route_by_rules(message, has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "record"


@pytest.mark.parametrize("message", ["cuanto pesa un bebe de 9 meses",
                                     "pesa 8,4 kg es normal?"])
def test_a_question_about_weight_is_not_a_diary_line(message):
    d = route_by_rules(message, has_account=True, facts=KNOWN_AGE)
    assert d is None or d.intent != "record"


def test_drops_are_a_medicine_for_the_fallback():
    assert fallback_intent("le puedo dar gotas para los gases") == "plan"


@pytest.mark.parametrize("message", ["cuanto apiretal le doy pesa 9 kilos",
                                     "how much tylenol can i give she weighs 7 kg"])
def test_a_dose_question_with_the_weight_in_it_is_never_a_diary_line(message):
    d = route_by_rules(message, has_account=True, facts=KNOWN_AGE)
    assert d is None or d.intent != "record"


def test_vitamin_k_is_not_shorthand():
    from adelia.agent.route import read_shorthand

    assert read_shorthand("le pusieron la vitamina k al nacer") == (
        "le pusieron la vitamina k al nacer")


# --- length and head circumference (2026-12-14) -------------------------------


@pytest.mark.parametrize("message", [
    "ya mide 72 cm",
    "talla 68 cm, PC 43",
    "perímetro craneal 43 cm",
    "En la revisión: peso 7,2 kg, talla 68 cm, PC 43 cm",
    "al nacer midió 50 cm",
])
def test_a_length_or_a_head_circumference_is_noted_by_rule(message):
    """A check-up is written as nouns with no verb. Without this rule, and with
    no model to ask, such a line was answered as a question."""
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "record", message


@pytest.mark.parametrize("message", [
    "¿cuánto mide?",
    "¿cómo va su talla?",
    "¿cómo va su perímetro craneal?",
    "¿cómo va su crecimiento?",
    "how tall is she?",
    "combien mesure-t-elle ?",
])
def test_a_question_about_her_growth_is_looked_up_in_her_notes(message):
    d = route_by_rules(message, locale="es", has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "track", message


@pytest.mark.parametrize("message,locale", [
    ("how long is she sleeping at night?", "en"),
    ("how long is she awake?", "en"),
    ("¿cuánto mide el bulto?", "es"),
])
def test_a_long_night_or_a_lump_is_not_looked_up_as_her_length(message, locale):
    """Her notes hold her own centimetres, nothing about these (review of
    2026-12-15): they go where they went before her length was a kind."""
    d = route_by_rules(message, locale=locale, has_account=True, facts=KNOWN_AGE)
    assert d is None or d.intent != "track", message


def test_a_measurement_with_a_worry_is_not_filed_away():
    d = route_by_rules("mide 68 cm y me preocupa que no crezca, ¿qué hago?", locale="es",
                       has_account=True, facts=KNOWN_AGE)
    assert d is None or d.intent != "record"


# --- the questions the "Preguntar" screen offers (2026-12-15) -----------------
#
# The screen shows two questions about her own notes, one tap each
# (apps/web/components/agent/agent-canvas.tsx, `showcaseAsk.fed` and
# `showcaseAsk.weight`). An example the product itself offers must not depend on
# a classifier that is down without a key: the rule reads it, and the diary
# knows what to count. Read from the catalogs, so a reworded example that the
# rule no longer reads fails here and not in front of her.

MESSAGES_DIR = Path(__file__).resolve().parents[3] / "apps" / "web" / "messages"
OFFERED = {"fed": (("feed",), 7), "weight": (("weight",), None)}


@pytest.mark.parametrize("locale", ["es", "en", "fr"])
@pytest.mark.parametrize("key", sorted(OFFERED))
def test_the_questions_the_ask_screen_offers_are_answered_from_her_notes(locale, key):
    catalog = json.loads((MESSAGES_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    question = catalog["showcaseAsk"][key]
    d = route_by_rules(question, locale=locale, has_account=True, facts=KNOWN_AGE)
    assert d is not None and d.intent == "track" and d.via == "rule", question
    ask = diary.parse_question(question)
    kinds, days = OFFERED[key]
    assert ask is not None and ask.kinds == kinds and ask.days == days, question
