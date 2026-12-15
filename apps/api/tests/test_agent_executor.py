import re
from unittest.mock import patch
from uuid import uuid4

import pytest

from adelia.agent.executor import execute_tool
from adelia.enrichment.profile_service import ProfileFacts, UNKNOWN_PROFILE
from adelia.services.chat_orchestrator import ChatEvent


def _child(age_months: int | None, sex: str | None = "F") -> ProfileFacts:
    return ProfileFacts(
        profile_id=uuid4(), display_name="Adel", date_of_birth=None,
        sex=sex, age_months=age_months,
    )


# --- evaluar_labs reads the age off the profile (audit 3.5) ----------------
#
# v0.1 compared every value against an adult range and took no age at all, so
# on a baby the card was wrong in both directions: false alarm (140 bpm ->
# "tachycardia" against 60-100, normal in an infant; Hb 10,5 -> "low" against
# 12,0-17,5, normal at 6 months) and, worse, false reassurance (38,0 C ->
# "low_grade fever", when under 3 months that is the NICE red column). Week 1
# disabled the tool outright; week 3 gives it bands, and one hard rule that
# no card can override.


async def test_38_degrees_at_2_months_is_a_referral_not_a_card():
    """The hard rule of item 3.5. The card is painted straight to the screen
    without passing the model, so a card here would be the app itself telling
    a parent that a NICE red flag is a data point."""
    out = await execute_tool("evaluar_labs", {"name": "temperatura", "value": 38.0},
                             user_id=uuid4(), profile_id=None, facts=_child(2))
    assert out.card is None
    assert "112" in out.text
    assert "urgencias" in out.text.lower()
    assert "mg/kg" not in out.text


@pytest.mark.parametrize("name,value,age,expected", [
    ("frecuencia cardiaca", 130.0, 6, "normal"),   # ERC 2021: 100-180 at that age
    ("hemoglobina", 11.0, 9, "normal"),            # WHO 2024 cutoff is 10.5
    ("leucocitos", 13.0, 2, "normal"),             # NICE NG143: 5 to 15
])
async def test_evaluar_labs_uses_the_band_for_the_age(name, value, age, expected):
    out = await execute_tool("evaluar_labs", {"name": name, "value": value},
                             user_id=uuid4(), profile_id=None, facts=_child(age))
    assert out.card is not None
    assert out.card["payload"]["flag"] == expected
    assert "Fuente:" in out.text


async def test_evaluar_labs_without_an_age_refuses_instead_of_guessing():
    out = await execute_tool("evaluar_labs", {"name": "hemoglobina", "value": 11.0},
                             user_id=uuid4(), profile_id=None, facts=UNKNOWN_PROFILE)
    assert out.card is None
    assert "edad" in out.text.lower()


async def test_evaluar_labs_without_a_pediatric_band_refuses():
    out = await execute_tool("evaluar_labs", {"name": "hba1c", "value": 6.0},
                             user_id=uuid4(), profile_id=None, facts=_child(9))
    assert out.card is None
    assert "pediatra" in out.text.lower()


def test_the_tool_description_tells_the_model_the_age_comes_from_the_profile():
    from adelia.agent.tools import TOOLS

    labs = next(t for t in TOOLS if t["name"] == "evaluar_labs")
    assert "EDAD" in labs["description"]
    assert "perfil" in labs["description"]


# --- buscar_en_expediente carries its citations out (audit 3.7) ------------
#
# Week 1 stripped the [ev_N] markers because AgentEvent had no citation field
# and the canvas painted plain text, so every marker on /dashboard pointed at
# nothing. The agent's SSE now carries both namespaces and the canvas renders
# the same evidence card as the chat, so the markers stay and travel with the
# sources they name.


def _events(text: str, evidence: list[dict], citations: list | None = None):
    async def _gen(**kwargs):
        for tok in text.split(" "):
            yield ChatEvent(type="token", content=tok + " ")
        yield ChatEvent(type="final", evidence_citations=evidence,
                        citations=citations or [])
    return _gen


async def test_buscar_en_expediente_keeps_markers_and_returns_the_citations():
    answer = "Regurgita tras cada toma; segun la guia es habitual [ev_1] y mejora [ev_2]."
    evidence = [
        {"tag": "ev_1", "organization": "NASPGHAN-ESPGHAN",
         "title": "Pediatric GER guideline", "year": 2018},
        {"tag": "ev_2", "organization": "AEP", "title": "Reflujo", "year": 2020},
    ]
    with patch("adelia.agent.executor.answer_question_streaming", _events(answer, evidence)):
        out = await execute_tool("buscar_en_expediente", {"query": "reflujo"},
                                 user_id=uuid4(), profile_id=None, facts=_child(6))

    assert re.findall(r"\[ev_\d+\]", out.text) == ["[ev_1]", "[ev_2]"]
    assert len(out.evidence_citations) == 2


async def test_buscar_en_expediente_without_evidence_returns_nothing_to_cite():
    with patch("adelia.agent.executor.answer_question_streaming",
               _events("No tengo evidencia sobre esto.", [])):
        out = await execute_tool("buscar_en_expediente", {"query": "fiebre"},
                                 user_id=uuid4(), profile_id=None, facts=UNKNOWN_PROFILE)

    assert out.evidence_citations == []
    assert out.text == "No tengo evidencia sobre esto."


async def test_buscar_en_expediente_passes_the_profile_age_down():
    """Without this the chat's red-flag rule cannot know the baby is 2 months
    old unless the parent happens to type it."""
    seen = {}

    def _capture(**kwargs):
        seen.update(kwargs)
        return _events("ok", [])(**kwargs)

    with patch("adelia.agent.executor.answer_question_streaming", _capture):
        await execute_tool("buscar_en_expediente", {"query": "fiebre"},
                           user_id=uuid4(), profile_id=None, facts=_child(2))
    assert seen["age_months"] == 2


def test_the_agent_contract_now_reuses_the_markers_it_can_render():
    from adelia.services.answer_contract import agent_system_prompt

    for locale in ("es", "en", "fr"):
        prompt = agent_system_prompt(locale)
        assert "Fuentes citables" not in prompt
        assert "Reutiliza los marcadores" in prompt


async def test_percentil_tool_takes_age_and_sex_from_the_profile():
    seen = {}

    def _capture(**kwargs):
        seen.update(kwargs)
        return 50

    with patch("adelia.agent.executor.growth_percentile", _capture):
        out = await execute_tool("percentil_crecimiento",
                                 {"metric": "weight", "value": 5.6, "age_months": 99, "sex": "M"},
                                 user_id=uuid4(), profile_id=None, facts=_child(2, "F"))
    # The profile wins over whatever the model typed.
    assert seen["age_months"] == 2 and seen["sex"] == "F"
    assert "50" in out.text
    assert out.card and out.card["type"] == "insight"


async def test_percentil_tool_says_below_the_table_and_warns():
    """5 kg at 6 months is under P3 (5,8 for girls). The tool said "percentil 3"
    on a card in the tone of good news: the clamp made its own `p < 3` dead."""
    out = await execute_tool("percentil_crecimiento", {"metric": "weight", "value": 5.0},
                             user_id=uuid4(), profile_id=None, facts=_child(6, "F"))
    assert "por debajo del percentil 3" in out.text
    assert out.card["payload"]["tone"] == "warn"
    high = await execute_tool("percentil_crecimiento", {"metric": "weight", "value": 11.0},
                              user_id=uuid4(), profile_id=None, facts=_child(6, "F"))
    assert "por encima del percentil 97" in high.text
    assert high.card["payload"]["tone"] == "warn"
    mid = await execute_tool("percentil_crecimiento", {"metric": "weight", "value": 7.3},
                             user_id=uuid4(), profile_id=None, facts=_child(6, "F"))
    assert "en el percentil 50" in mid.text and mid.card["payload"]["tone"] == "positive"


async def test_percentil_tool_reads_the_exact_age_when_it_knows_the_birthday():
    from datetime import date, datetime, timedelta

    from adelia.agent.graph import LOCAL_TZ
    from adelia.enrichment.profile_service import ProfileFacts

    seen = {}

    def _capture(**kwargs):
        seen.update(kwargs)
        return 50

    born = datetime.now(LOCAL_TZ).date() - timedelta(days=45)
    assert isinstance(born, date)
    facts = ProfileFacts(None, "Nora", born, "F", 1)
    with patch("adelia.agent.executor.growth_percentile", _capture):
        await execute_tool("percentil_crecimiento", {"metric": "weight", "value": 4.5},
                           user_id=uuid4(), profile_id=None, facts=facts)
    assert round(seen["age_months"], 2) == round(45 / 30.4375, 2)


async def test_percentil_tool_reads_a_head_circumference_against_its_table():
    out = await execute_tool("percentil_crecimiento", {"metric": "head", "value": 42.2},
                             user_id=uuid4(), profile_id=None, facts=_child(6, "F"))
    assert out.text == "El perímetro craneal está en el percentil 50 para 6 meses."
    length = await execute_tool("percentil_crecimiento", {"metric": "height", "value": 65.7},
                                user_id=uuid4(), profile_id=None, facts=_child(6, "F"))
    # 65,7 cm on day 183: WHO's median there is 65,8.
    assert length.text == "La talla está en el percentil 49 para 6 meses."


async def test_percentil_tool_uses_the_corrected_age_of_a_preterm_baby_and_says_it():
    """Born at 32 weeks, 134 days ago: 78 days by her corrected age. The table
    is read there, and the answer names both ages so nobody compares the number
    with the wrong column of the health booklet."""
    from datetime import datetime, timedelta

    from adelia.agent.graph import LOCAL_TZ

    seen = {}

    def _capture(**kwargs):
        seen.update(kwargs)
        return 34

    born = datetime.now(LOCAL_TZ).date() - timedelta(days=134)
    preterm = ProfileFacts(None, "Lucía", born, "F", 4, gestational_weeks=32)
    with patch("adelia.agent.executor.growth_percentile", _capture):
        out = await execute_tool("percentil_crecimiento", {"metric": "weight", "value": 5.2},
                                 user_id=uuid4(), profile_id=None, facts=preterm)
    assert round(seen["age_months"], 3) == round(78 / 30.4375, 3)
    assert out.text == ("El peso está en el percentil 34 para 2 meses de edad corregida "
                        "(nació en la semana 32; por calendario tiene 4 meses).")

    at_term = ProfileFacts(None, "Lucía", born, "F", 4, gestational_weeks=40)
    with patch("adelia.agent.executor.growth_percentile", _capture):
        plain = await execute_tool("percentil_crecimiento", {"metric": "weight", "value": 5.2},
                                   user_id=uuid4(), profile_id=None, facts=at_term)
    assert round(seen["age_months"], 3) == round(134 / 30.4375, 3)
    assert plain.text == "El peso está en el percentil 34 para 4 meses."


async def test_one_month_is_said_in_the_singular():
    """«El peso está en el percentil 50 para 1 meses.»"""
    from datetime import datetime, timedelta

    from adelia.agent.graph import LOCAL_TZ

    async def said(days, months, weeks=None):
        born = datetime.now(LOCAL_TZ).date() - timedelta(days=days)
        facts = ProfileFacts(None, "Lucía", born, "F", months, gestational_weeks=weeks)
        with patch("adelia.agent.executor.growth_percentile", lambda **_: 50):
            return (await execute_tool("percentil_crecimiento", {"metric": "weight", "value": 4.2},
                                       user_id=uuid4(), profile_id=None, facts=facts)).text

    assert await said(40, 1) == "El peso está en el percentil 50 para 1 mes."
    # 95 days, born seven weeks early: 46 days corrected.
    assert await said(95, 3, weeks=33) == (
        "El peso está en el percentil 50 para 1 mes de edad corregida "
        "(nació en la semana 33; por calendario tiene 3 meses).")

    unknown = await execute_tool("evaluar_labs", {"name": "ferritina rara", "value": 4},
                                 user_id=uuid4(), profile_id=None,
                                 facts=ProfileFacts(None, "Lucía", None, "F", 1))
    assert "al mes" in unknown.text and "1 meses" not in unknown.text


async def test_percentil_tool_gives_no_percentile_before_the_day_she_was_due():
    from datetime import datetime, timedelta

    from adelia.agent.graph import LOCAL_TZ

    born = datetime.now(LOCAL_TZ).date() - timedelta(days=21)
    early = ProfileFacts(None, "Lucía", born, "F", 0, gestational_weeks=30)
    out = await execute_tool("percentil_crecimiento", {"metric": "weight", "value": 1.6},
                             user_id=uuid4(), profile_id=None, facts=early)
    assert "no le doy un percentil" in out.text and "prematuros" in out.text
    assert out.card is None


async def test_percentil_tool_without_a_profile_asks_for_the_data():
    out = await execute_tool("percentil_crecimiento",
                             {"metric": "weight", "value": 5.6},
                             user_id=uuid4(), profile_id=None, facts=UNKNOWN_PROFILE)
    assert out.card is None
    assert "fecha de nacimiento" in out.text


async def test_unknown_tool():
    out = await execute_tool("nope", {}, user_id=uuid4(), profile_id=None)
    assert "desconocida" in out.text.lower()
