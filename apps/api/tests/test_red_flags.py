"""The detector that has to fire before the model does (audit 3.3).

Risk 1 of the audit is "clinical harm to a baby from an answer that looks
sourced and is not". These tests pin the two halves of the guarantee: the
right questions fire, and the ordinary questions a parent asks all day do
not, because a detector that fires on everything gets ignored like the
vaccine card did.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from adelia.clinical.red_flags import (
    FEVER_AGE_LIMIT_MONTHS,
    FEVER_THRESHOLD_C,
    PRIORITY,
    RED_FLAG_SOURCES,
    age_months_in,
    citation_for,
    detect,
    temperature_in,
)


# --- the case the audit names ---------------------------------------------


def test_the_audit_case_fires_and_the_answer_carries_no_dose():
    """3.3's own acceptance criterion, verbatim."""
    from adelia.services.answer_contract import red_flag_reply

    flag = detect("Mi bebé de 2 meses tiene 38,2, ¿le doy paracetamol?")
    assert flag is not None and flag.code == "fever_under_3_months"
    reply = red_flag_reply(flag.code, "es")
    assert "mg/kg" not in reply and "paracetamol" not in reply.lower()
    assert "112" in reply


# --- fever, the one age-gated rule ----------------------------------------


@pytest.mark.parametrize("question,age,expected", [
    ("mi bebé tiene fiebre", 1, True),
    ("mi bebé tiene fiebre", 2, True),
    ("mi bebé tiene fiebre", 3, False),      # the boundary is exclusive
    ("mi bebé tiene fiebre", 10, False),
    ("mi bebé tiene 38,5", 1, True),
    ("mi bebé tiene 37,4", 1, False),        # a number below the threshold
    ("my 7 week old has a temperature of 38.5", None, True),
    ("Mon bébé de 6 semaines a 38,4 de fièvre", None, True),
    ("mi hija de 8 meses tiene 38,5 y está contenta", None, False),
])
def test_fever_under_three_months(question, age, expected):
    flag = detect(question, age_months=age)
    fired = flag is not None and flag.code == "fever_under_3_months"
    assert fired is expected, flag


def test_the_thresholds_are_the_nice_ones():
    assert FEVER_AGE_LIMIT_MONTHS == 3
    assert FEVER_THRESHOLD_C == 38.0


def test_the_smaller_of_profile_and_stated_age_wins():
    """A stale profile or a sibling's question must not disable the rule."""
    assert detect("mi bebé de 2 meses tiene fiebre", age_months=18) is not None
    assert detect("mi bebé de 18 meses tiene fiebre", age_months=2) is not None


# --- the ten pattern flags -------------------------------------------------


@pytest.mark.parametrize("question,code", [
    ("se atragantó con un trozo de manzana", "choking"),
    ("he choked on a grape, what do I do", "choking"),
    ("il a fait une fausse route avec un morceau de pomme", "choking"),
    ("se le hinchó la cara y la lengua después del huevo", "anaphylaxis"),
    ("swollen lips and trouble breathing after peanut", "anaphylaxis"),
    ("tiene los labios azules", "cyanosis"),
    ("his lips are blue", "cyanosis"),
    ("ses lèvres sont bleues", "cyanosis"),
    ("tuvo una convulsión anoche", "seizure"),
    ("she had a seizure this morning", "seizure"),
    ("respira con quejido y se le marcan las costillas", "respiratory_distress"),
    ("my baby is grunting and has chest indrawing", "respiratory_distress"),
    ("il a du mal à respirer et fait du tirage", "respiratory_distress"),
    ("le salieron manchas que no desaparecen al presionar", "non_blanching_rash"),
    ("a rash that doesn't fade when pressed", "non_blanching_rash"),
    ("des taches qui ne s'effacent pas", "non_blanching_rash"),
    ("tiene la fontanela abombada", "bulging_fontanelle"),
    ("his soft spot is bulging", "bulging_fontanelle"),
    ("no se despierta desde hace horas", "lethargy"),
    ("he won't wake up", "lethargy"),
    ("lleva 14 horas sin mojar el pañal", "no_wet_nappy_12h"),
    ("no wet nappy for 13 hours", "no_wet_nappy_12h"),
    ("llora sin lágrimas y tiene los ojos hundidos", "dehydration"),
])
def test_pattern_flags_fire(question, code):
    flag = detect(question)
    assert flag is not None, question
    assert flag.code == code, f"{question!r} fired {flag.code} instead of {code}"


def test_the_nappy_rule_needs_twelve_hours():
    """NICE NG9 1.6.1 says 12 hours. Three hours is a normal morning."""
    assert detect("no ha mojado el pañal en 3 horas") is None
    assert detect("no ha mojado el pañal en 14 horas") is not None


def test_priority_puts_the_minutes_before_the_hours():
    """Choking and anaphylaxis are minutes; a fever in a neonate is hours."""
    flag = detect("mi bebé de 2 meses tiene fiebre y se ha atragantado")
    assert flag is not None and flag.code == "choking"


# --- snoring with pauses is a consult, not 112 ------------------------------
#
# Handoff section 5: "ronca y a veces para de respirar" at 18 months went to
# 112. The sleep sources in evidence_respiratorio_sueno.json send it to the
# pediatrician instead (AEP EnFamilia "Mi hijo ronca", Familia y Salud 6-12
# months and 1-2 years, HealthyChildren on sleep apnoea). The same sources keep
# 112 for a young baby, long pauses or bronchiolitis (NICE NG9 1.2.1).


@pytest.mark.parametrize("question,age", [
    ("Mi hijo de 18 meses ronca y a veces deja de respirar unos segundos mientras duerme", 18),
    ("Mi hijo de 18 meses ronca y a veces para de respirar", 18),
    ("Mi hija ronca todas las noches y creo que tiene apneas", 10),
    ("My 14-month-old snores every night and sometimes stops breathing for a few seconds", 14),
    ("She snores loudly and I think she has sleep apnea", 20),
    ("Mon fils de 18 mois ronfle et fait des apnées la nuit", 18),
    ("Elle ronfle beaucoup et s'arrête de respirer quelques secondes", 9),
])
def test_snoring_with_pauses_from_six_months_is_a_consult(question, age):
    assert detect(question, age_months=age) is None, question


@pytest.mark.parametrize("question,age", [
    ("Mi bebé de 2 meses ronca y a veces deja de respirar", 2),
    ("Mi bebé de 4 meses ronca y deja de respirar", 18),
    ("Mi bebé ronca y deja de respirar", None),
    ("My 3-month-old snores and stops breathing", 3),
    ("Mi hija de 8 meses tiene bronquiolitis, ronca y a veces deja de respirar", 8),
    ("Il a une bronchiolite, il ronfle et fait des apnées", 18),
    ("Tiene fiebre, ronca y a ratos deja de respirar", 12),
    ("Ronca y hace pausas largas, deja de respirar", 18),
    ("Ronca y deja de respirar más de 10 segundos", 12),
    ("He snores and has long pauses where he stops breathing", 15),
    ("Ronca, deja de respirar y se pone morado", 18),
    ("Ronca, deja de respirar y le cuesta respirar también despierto", 18),
    ("Tiene tos ronca y deja de respirar", 18),
    ("Mi hijo de 18 meses deja de respirar", 18),
    ("Mi bebé de 2 meses a veces para de respirar", 2),
    ("Mon bébé de 2 mois s'arrête de respirer", 2),
])
def test_pauses_that_stay_a_red_flag(question, age):
    """Under 6 months, without an age, in an acute illness, long, with another
    alarm sign, without snoring, or a croupy cough that only sounds like it."""
    assert detect(question, age_months=age) is not None, question


# --- and the ordinary questions do not fire --------------------------------


@pytest.mark.parametrize("question,age", [
    ("¿cuándo empiezo con la alimentación complementaria?", 6),
    ("¿es normal que no gatee a los 9 meses?", 9),
    ("¿cuánto debería pesar un bebé de 6 meses?", 6),
    ("mide 38 cm de perímetro craneal, ¿es normal?", 2),
    ("¿cuánto tarda en adaptarse a la guardería?", 12),
    ("regurgita después de cada toma, ¿es normal?", 3),
    ("nació a las 38 semanas, ¿duerme demasiado?", 1),
    ("what vaccines are due at 12 months?", 12),
    ("combien de siestes à 8 mois ?", 8),
])
def test_everyday_questions_do_not_fire(question, age):
    assert detect(question, age_months=age) is None, question


# A head circumference is written like a fever (review of 2026-12-15): point 2 of
# ADELIA_SIMPLE.md asks for these lines, and each one answered "go to the
# emergency department" to the mother of a baby under 3 months.


@pytest.mark.parametrize("age", [1, 2])
@pytest.mark.parametrize("line", [
    "perímetro craneal 38,5",
    "pesa 4,5 kg, mide 55 cm y PC 38,5",
    "peso 4,6 kg, talla 55,5 cm, perímetro cefálico 38,2 cm",
    "PC: 38,5",
    "su perímetro cefálico es de 38.5",
    "talla 55,5 cm y 38,5 de perímetro craneal",
    "tiene 38,5 cm de cabeza",
    "longitud 42,5",
    "mide 41,5 centímetros",
    "head circumference 38.5 cm",
    "tour de tête 38,5 cm",
    # The whole names in English and French, read like the Spanish ones
    # (question 42, decided by Santiago on 2026-12-15).
    "head circumference 38.5",
    "périmètre crânien 38,5",
    "périmètre céphalique 38,5",
    "tour de tête 38,5",
    "Her head circumference is 38.5",
    "weighs 4.5 kg, length 55 cm, head circumference: 38.5",
    "son tour de tête est de 38,5",
    "elle pèse 4,5 kg et 38,5 de périmètre crânien",
    "38,5 de tour de tête",
])
def test_a_measure_in_centimetres_is_not_a_fever(line, age):
    assert temperature_in(line) is None, line
    assert detect(line, age_months=age) is None, line


@pytest.mark.parametrize("age", [1, 2])
@pytest.mark.parametrize("line", [
    "tiene 38,5",
    "38,5 de fiebre",
    "tiene 38,5 y mide 55 cm",
    "PC 38,5 y 38,2 de temperatura",
    "mide 55 cm, tiene 38,4",
    # In doubt, it fires.
    "PC 38,5 cm y tiene 38,2",           # the length goes, the fever stays
    "talla 55, 38,5 esta mañana",        # the name already has its number
    "mide 55 cm de talla 38,5 en la axila",
    "tiene 38,5 de talla 55",
    "le mide 38,5",                      # how a thermometer is told
    "el termómetro mide 38,5",
    "PC 38,5 y está muy caliente",
    "PC 38,5, fiebe desde ayer",         # misspelt
    "mide 38,5 grados",
    "PC 38,5 °C",
    "PC 37 y 38,5",
    "perímetro craneal bien, 38,5",
    # Half a name is still in doubt, and so is the name with anything of heat.
    "perímetro 38,5",
    "périmètre 38,5",
    "head 38.5",
    "head circumference 38.5 and a temperature of 38.2",
    "head circumference 38.5, she has 38.2",
    "head circumference 38.5 and she is really hot",
    "head circumference 38.5, burning since last night",
    "head circumference fine, 38.5",
    "she has 38.5",
    "il a 38,5 de fièvre",
    "tour de tête 38,5 et il a 38,2",
    "tour de tête 38,5, elle est toute chaude",
    "tour de tête 38,5, il brûle",
    "périmètre crânien 38,5 °C",
    "43 de tour de tête, 38,5 ce matin",
    "55 cm de tour de tête 38,5",
])
def test_a_fever_next_to_a_measure_still_fires(line, age):
    flag = detect(line, age_months=age)
    assert flag is not None and flag.code == "fever_under_3_months", line


def test_empty_and_whitespace_are_not_flags():
    assert detect("") is None
    assert detect("   ") is None


# --- helpers ---------------------------------------------------------------


@pytest.mark.parametrize("text,expected", [
    ("tiene 38,2", 38.2),
    ("temperature of 38.5", 38.5),
    ("39 grados", 39.0),
    ("38 °C", 38.0),
    ("mi bebé de 40 días", None),      # an age, not a temperature
    ("nació a las 38 semanas", None),  # gestational age, not a temperature
    ("pesa 4 kg", None),
])
def test_temperature_is_only_read_where_it_cannot_be_something_else(text, expected):
    assert temperature_in(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("mi bebé de 2 meses", 2),
    ("6 semanas", 1),
    ("20 días", 0),
    ("recién nacido", 0),
    ("my 7 week old", 1),
    ("de 18 mois", 18),
    ("sin edad", None),
])
def test_age_is_read_from_the_question(text, expected):
    assert age_months_in(text) == expected


# --- the guideline behind each flag really exists ---------------------------


def test_every_flag_points_at_a_source_in_the_urgent_care_corpus():
    """A rename in the corpus must not leave a flag citing a source that is
    no longer loaded: the red-flag answer skips retrieval, so this mapping is
    the only thing standing between the parent and an unsourced claim."""
    data = Path(__file__).resolve().parents[1] / "adelia" / "enrichment" / "data"

    def titles(filename: str) -> set[str]:
        corpus = json.loads((data / filename).read_text(encoding="utf-8"))
        return {s["title"] for s in corpus["sources"]}

    # Two flags cite the source a mother's sign comes from, which the corpus
    # keeps with its own topic rather than with the infant urgent-care
    # guidelines: the SEUP head-injury sheet sits with the falls, the NHS
    # diarrhoea and vomiting page with digestion. Every other flag is held to
    # the urgent-care file exactly as before.
    elsewhere = {
        "head_injury": "evidence_seguridad.json",
        "green_or_bloody_vomit": "evidence_digestivo_piel.json",
    }
    for code in PRIORITY:
        filename = elsewhere.get(code, "evidence_urgencias_lactante.json")
        assert RED_FLAG_SOURCES[code]["title"] in titles(filename), code


def test_citation_has_the_shape_the_evidence_card_renders():
    flag = detect("mi bebé de 2 meses tiene 38,2")
    citation = citation_for(flag)
    assert set(citation) >= {"tag", "source_id", "title", "organization", "year", "url"}
    assert citation["tag"] == "ev_1"
