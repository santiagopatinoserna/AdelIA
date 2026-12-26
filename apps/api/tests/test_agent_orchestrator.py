import pytest

from unittest.mock import patch
from uuid import uuid4
from adelia.agent.orchestrator import run_turn

async def _collect(gen):
    return [e async for e in gen]

def _fake_provider(steps, seen_systems=None):
    class P:
        def __init__(self): self._i = 0
        async def stream_step(self, *, system, messages, tools):
            if seen_systems is not None:
                seen_systems.append(system)
            for ev in steps[self._i]:
                yield ev
            self._i += 1
    return P()

# Until 2026-11-11 these three sent messages nobody could place («hi», «¿mi Hb?»,
# «¿es normal?»), which went to the tool loop; they now take the sourced answer
# (tests/test_conversation_graph.py). Her own data still goes to the loop, which
# is what these tests are about.
async def test_plain_answer_streams_tokens():
    steps = [[{"type": "token", "text": "Hola"}, {"type": "stop", "stop_reason": "end_turn"}]]
    with patch("adelia.agent.orchestrator.get_provider", return_value=_fake_provider(steps)):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None,
                                         message="¿en qué percentil está?"))
    assert any(e.type == "token" and e.content == "Hola" for e in events)
    assert events[-1].type == "final"

async def test_read_tool_emits_card_then_final():
    steps = [
        [{"type": "tool_call", "id": "t1", "name": "evaluar_labs",
          "args": {"name": "Hb", "value": 9.0}}, {"type": "stop", "stop_reason": "tool_use"}],
        [{"type": "token", "text": "Tu Hb está baja."}, {"type": "stop", "stop_reason": "end_turn"}],
    ]
    from adelia.agent.executor import ToolOutcome
    from adelia.agent import cards
    outcome = ToolOutcome(text="Hb baja", card=cards.card_lab("l1", "Hb", 9.0, "g/dL", "low", "12-16", "Bajo"))
    with patch("adelia.agent.orchestrator.get_provider", return_value=_fake_provider(steps)), \
         patch("adelia.agent.orchestrator.execute_tool", return_value=outcome):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None,
                                         message="¿mi Hb en la última analítica?"))
    assert any(e.type == "card" and e.card["type"] == "lab" for e in events)
    assert events[-1].type == "final"

async def test_write_tool_emits_confirm_and_stops():
    steps = [[{"type": "tool_call", "id": "t1", "name": "generar_briefing",
               "args": {"specialty": "peds"}}, {"type": "stop", "stop_reason": "tool_use"}]]
    with patch("adelia.agent.orchestrator.get_provider", return_value=_fake_provider(steps)):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None, message="haz el briefing"))
    confirms = [e for e in events if e.type == "card" and e.card["type"] == "confirm"]
    assert confirms and confirms[0].card["payload"]["tool_name"] == "generar_briefing"


@pytest.mark.parametrize("locale", ["es", "en", "fr"])
async def test_agent_system_prompt_carries_the_answer_contract(locale):
    """Audit 4.1: /dashboard renders this agent, not the chat, and its whole
    system prompt used to be three persona sentences. It must now be bound by
    the same contract the chat is: cite or do not interpret, closing
    disclaimer, and the exact wording for "I do not know"."""
    from adelia.services.answer_contract import answer_contract, no_evidence_reply

    seen: list[str] = []
    steps = [[{"type": "token", "text": "Hola"}, {"type": "stop", "stop_reason": "end_turn"}]]
    with patch("adelia.agent.orchestrator.get_provider",
               return_value=_fake_provider(steps, seen)):
        await _collect(run_turn(user_id=uuid4(), profile_id=None,
                                      message="¿qué vacunas le tocan?", locale=locale))

    assert len(seen) == 1
    system = seen[0]
    assert answer_contract(locale) in system
    assert no_evidence_reply(locale) in system
    assert "[ev_1]" in system
    assert "buscar_en_expediente" in system


def test_agent_and_chat_share_one_contract():
    """Same clauses, one module. If these ever diverge again, the default
    screen is answering under different rules than the chat."""
    from adelia.services.answer_contract import (
        agent_system_prompt,
        answer_contract,
        chat_system_prompt,
    )

    for locale in ("es", "en", "fr"):
        clauses = answer_contract(locale)
        assert clauses in chat_system_prompt(locale)
        assert clauses in agent_system_prompt(locale)


# ---------------------------------------------------------------------------
# Red flags reach the default screen too (audit 3.3)
#
# /dashboard renders the agent, not the chat, so this is the surface where a
# frightened parent actually types. The provider below would answer if it were
# ever called; the assertion is that it is not.
# ---------------------------------------------------------------------------


def _exploding_provider():
    class P:
        async def stream_step(self, *, system, messages, tools):
            raise AssertionError("the generative model must not be called on a red flag")
            yield  # pragma: no cover
    return P()


async def test_a_red_flag_answers_without_calling_the_model():
    from adelia.enrichment.profile_service import ProfileFacts

    facts = ProfileFacts(profile_id=None, display_name="Adel", date_of_birth=None,
                         sex="F", age_months=2)
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts):
        events = await _collect(run_turn(
            user_id=uuid4(), profile_id=None,
            message="Mi bebé tiene 38,2, ¿le doy paracetamol?"))
    text = "".join(e.content for e in events if e.type == "token")
    assert "112" in text
    assert "mg/kg" not in text and "paracetamol" not in text.lower()
    final = events[-1]
    assert final.type == "final"
    assert len(final.evidence_citations) == 1
    assert "NG143" in final.evidence_citations[0]["title"]


async def test_an_ordinary_question_still_reaches_the_model():
    """Since the graph (AGENT_GRAPH step 5) a fact question reaches the model
    through the chat's contract path, not the tool loop: what matters here
    is that the guard lets it through."""
    from adelia.enrichment.profile_service import UNKNOWN_PROFILE
    from tests.test_chat_orchestrator import _evidence_match

    async def fake_stream(*args, **kwargs):
        yield "Claro"

    with patch("adelia.agent.orchestrator.load_profile_facts", return_value=UNKNOWN_PROFILE), \
         patch("adelia.services.chat_orchestrator.detect_temporal_intent", return_value=None), \
         patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks", return_value=[]), \
         patch("adelia.services.chat_orchestrator.embed_texts", return_value=[[0.1] * 1024]), \
         patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query",
               return_value=[_evidence_match()]), \
         patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
        events = await _collect(run_turn(
            user_id=uuid4(), profile_id=None,
            message="¿cuándo empiezo con la alimentación complementaria?"))
    assert any(e.type == "token" and e.content == "Claro" for e in events)


# ---------------------------------------------------------------------------
# Citations ride the SSE (audit 3.7)
# ---------------------------------------------------------------------------


async def test_final_event_carries_one_citation_per_marker():
    """The audit's own criterion for 3.7: as many markers in the text as
    citations in the payload, and no orphan in either direction."""
    import re

    from adelia.agent.executor import ToolOutcome
    from adelia.enrichment.profile_service import UNKNOWN_PROFILE

    outcome = ToolOutcome(
        text="Regurgita [1] y suele mejorar [ev_2].",
        citations=[{"chunk_id": "c1"}, {"chunk_id": "c2"}],
        evidence_citations=[
            {"tag": "ev_1", "title": "A"},
            {"tag": "ev_2", "title": "B"},
            {"tag": "ev_3", "title": "C"},
        ],
    )
    steps = [
        [{"type": "tool_call", "id": "t1", "name": "buscar_en_expediente",
          "args": {"query": "reflujo"}}],
        [{"type": "token", "text": "Regurgita [1] y suele mejorar [ev_1]."},
         {"type": "stop", "stop_reason": "end_turn"}],
    ]
    captured: list[list[dict]] = []

    class P:
        def __init__(self): self._i = 0
        async def stream_step(self, *, system, messages, tools):
            captured.append(list(messages))
            for ev in steps[self._i]:
                yield ev
            self._i += 1

    with patch("adelia.agent.orchestrator.get_provider", return_value=P()), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=UNKNOWN_PROFILE), \
         patch("adelia.agent.orchestrator.execute_tool", return_value=outcome):
        # Her own record goes to the tool loop (AGENT_GRAPH step 5); a fact
        # question like "¿es normal que regurgite?" now takes the contract path.
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None,
                                         message="¿qué ponía en el último informe del pediatra?"))

    final = events[-1]
    assert final.type == "final"
    # Two markers were used, one evidence source was never cited: it is gone.
    assert len(final.citations) == 1
    assert len(final.evidence_citations) == 1
    assert final.evidence_citations[0]["title"] == "B"
    assert final.evidence_citations[0]["tag"] == "ev_1"
    # And the text handed to the model was renumbered to match.
    tool_result = captured[-1][-1]["content"][0]["content"]
    patient = re.findall(r"\[(\d+)\]", tool_result)
    evidence = re.findall(r"\[ev_(\d+)\]", tool_result)
    assert patient == ["1"] and evidence == ["1"]


async def test_a_turn_with_no_tool_call_reports_no_citations():
    from adelia.enrichment.profile_service import UNKNOWN_PROFILE

    steps = [[{"type": "token", "text": "Hola"}, {"type": "stop", "stop_reason": "end_turn"}]]
    with patch("adelia.agent.orchestrator.get_provider", return_value=_fake_provider(steps)), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=UNKNOWN_PROFILE):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None, message="hola"))
    assert events[-1].citations == [] and events[-1].evidence_citations == []


async def test_a_red_flag_answers_even_with_no_llm_key_configured():
    """Found live on 2026-08-31: `get_provider()` ran as the first statement
    of the turn, so a stack with no key returned an empty stream for a red
    flag. The one answer that needs no model was the one a missing model
    prevented."""
    from adelia.enrichment.profile_service import UNKNOWN_PROFILE

    def _no_key():
        raise RuntimeError("No agent LLM key configured")

    with patch("adelia.agent.orchestrator.get_provider", _no_key), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=UNKNOWN_PROFILE):
        events = await _collect(run_turn(
            user_id=uuid4(), profile_id=None,
            message="des taches qui ne s'effacent pas quand j'appuie", locale="fr"))
    text = "".join(e.content for e in events if e.type == "token")
    assert "112" in text
    assert not any(e.type == "error" for e in events)


async def test_a_normal_turn_still_surfaces_a_missing_key_as_an_error():
    """Lazy is not silent: without a red flag, a missing key must still be an
    error event and not an empty bubble."""
    from adelia.enrichment.profile_service import UNKNOWN_PROFILE

    def _no_key():
        raise RuntimeError("No agent LLM key configured")

    with patch("adelia.agent.orchestrator.get_provider", _no_key), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=UNKNOWN_PROFILE):
        events = await _collect(run_turn(
            user_id=uuid4(), profile_id=None, message="hola"))
    assert any(e.type == "error" for e in events)


async def test_the_agent_hands_the_profile_name_and_age_to_the_subject(monkeypatch):
    """settings.implicit_subject_expansion (agent/implicit_subject.py): the
    /dashboard agent searches through the chat's retrieval, with the active
    child's age in the prefix and her name counted as the subject."""
    from adelia.config import settings
    from adelia.enrichment.profile_service import ProfileFacts

    monkeypatch.setattr(settings, "implicit_subject_expansion", True)
    monkeypatch.setattr(settings, "lay_query_expansion", False)
    facts = ProfileFacts(profile_id=None, display_name="Nora", date_of_birth=None,
                         sex=None, age_months=7)
    texts: list[list[str]] = []

    async def fake_embed(batch):
        texts.append(list(batch))
        return [[0.1] * 1024 for _ in batch]

    async def fake_stream(*args, **kwargs):
        yield "Claro"

    for message in ("Tiene diarrea desde ayer, ¿qué hago?", "Nora tiene diarrea, ¿qué hago?"):
        with patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts), \
             patch("adelia.services.chat_orchestrator.detect_temporal_intent",
                   return_value=None), \
             patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks",
                   return_value=[]), \
             patch("adelia.services.chat_orchestrator.embed_texts", fake_embed), \
             patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query",
                   return_value=[]), \
             patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
            await _collect(run_turn(user_id=uuid4(), profile_id=None, message=message))
    assert texts == [
        ["Tiene diarrea desde ayer, ¿qué hago?",
         "Mi bebé de 7 meses: Tiene diarrea desde ayer, ¿qué hago?"],
        ["Nora tiene diarrea, ¿qué hago?"],
    ]


async def test_the_final_state_is_handed_to_an_observer_without_changing_the_stream():
    """The conversation battery (scripts/conversation_battery.py) runs a
    /dashboard turn through this very function and needs to know what the
    graph decided (kind, intent, the kind of turn), which the SSE frames do
    not carry. The frames stay exactly what the panel reads."""
    from adelia.enrichment.profile_service import ProfileFacts

    facts = ProfileFacts(profile_id=None, display_name="Adel", date_of_birth=None,
                         sex="F", age_months=2)
    seen: list[dict] = []
    with patch("adelia.agent.orchestrator.get_provider", _exploding_provider), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts):
        observed = await _collect(run_turn(
            user_id=uuid4(), profile_id=None, message="Tiene 38,5 de fiebre",
            on_final=seen.append))
        plain = await _collect(run_turn(
            user_id=uuid4(), profile_id=None, message="Tiene 38,5 de fiebre"))

    assert [(e.type, e.content) for e in observed] == [(e.type, e.content) for e in plain]
    (final,) = seen
    assert final["kind"] == "red_flag"
    assert final["conversation"].kind == "new"


async def test_the_stages_of_a_sourced_answer_reach_the_panel():
    from adelia.enrichment.profile_service import UNKNOWN_PROFILE
    from tests.test_chat_orchestrator import _evidence_match

    async def fake_stream(*args, **kwargs):
        yield "Claro"

    with patch("adelia.agent.orchestrator.load_profile_facts", return_value=UNKNOWN_PROFILE), \
         patch("adelia.services.chat_orchestrator.detect_temporal_intent", return_value=None), \
         patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks", return_value=[]), \
         patch("adelia.services.chat_orchestrator.embed_texts", return_value=[[0.1] * 1024]), \
         patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query",
               return_value=[_evidence_match()]), \
         patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
        events = await _collect(run_turn(
            user_id=uuid4(), profile_id=None,
            message="¿cuándo empiezo con la alimentación complementaria?"))
    stages = [(e.content, e.sources) for e in events if e.type == "status"]
    assert stages == [("searching", 0), ("writing", 1)]
    assert [e.type for e in events].index("status") < [e.type for e in events].index("token")


async def test_each_turn_logs_where_its_time_went_and_never_her_words(caplog):
    """The 21 s from «Preguntar» to the first word of 2026-12-26 could only be pieced
    together from the battery: a real visitor's turn left no trace of its stages. One
    line per turn now says them, without a word of what she wrote."""
    import logging

    from adelia.enrichment.profile_service import UNKNOWN_PROFILE
    from tests.test_chat_orchestrator import _evidence_match

    async def fake_stream(*args, **kwargs):
        yield "Claro"

    message = "¿cuándo empiezo con la alimentación complementaria?"
    with caplog.at_level(logging.INFO, logger="adelia.agent.orchestrator"), \
         patch("adelia.agent.orchestrator.load_profile_facts", return_value=UNKNOWN_PROFILE), \
         patch("adelia.services.chat_orchestrator.detect_temporal_intent", return_value=None), \
         patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks", return_value=[]), \
         patch("adelia.services.chat_orchestrator.embed_texts", return_value=[[0.1] * 1024]), \
         patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query",
               return_value=[_evidence_match()]), \
         patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
        await _collect(run_turn(user_id=uuid4(), profile_id=None, message=message))
    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("agent turn")]
    for key in ("kind=answer", "intent=question", "via=rule", "shape=question", "sources=1",
                "searching_s=", "writing_s=", "first_s=", "total_s=", "route_s="):
        assert key in line, (key, line)
    assert "alimentación" not in line and "cuándo" not in line


@pytest.mark.parametrize("effort", [None, "low"])
async def test_the_dashboard_hands_the_graphs_effort_to_the_answering_model(monkeypatch, effort):
    """settings.answer_effort_question (2026-11-11): the graph picks the effort, the
    agent's stream carries it to the provider; unset, the call is what it was."""
    from adelia.config import settings
    from adelia.enrichment.profile_service import UNKNOWN_PROFILE
    from tests.test_chat_orchestrator import _evidence_match

    monkeypatch.setattr(settings, "answer_effort_question", effort)
    seen: list[dict] = []

    async def fake_stream(*args, **kwargs):
        seen.append(kwargs)
        yield "Claro"

    with patch("adelia.agent.orchestrator.load_profile_facts", return_value=UNKNOWN_PROFILE), \
         patch("adelia.services.chat_orchestrator.detect_temporal_intent", return_value=None), \
         patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks", return_value=[]), \
         patch("adelia.services.chat_orchestrator.embed_texts", return_value=[[0.1] * 1024]), \
         patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query",
               return_value=[_evidence_match()]), \
         patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
        await _collect(run_turn(
            user_id=uuid4(), profile_id=None,
            message="¿cuándo empiezo con la alimentación complementaria?"))
    assert len(seen) == 1
    assert seen[0].get("effort") == effort


# --- the development warning signs (agent/development_signs.py) -----------------------
#
# The battery with the real model (2026-11-11): «no gatea y ya tiene 10 meses» got
# UNICEF alone and no «Cuándo ir al médico». With settings.development_signs_retrieval
# on, the agent tells the account search the topic is about development; the model
# is handed the warning-signs fragment after the main one, and the card of the one
# it cites goes out with the answer.

def _titled(title: str):
    from dataclasses import replace

    from tests.test_chat_orchestrator import _evidence_match

    return replace(_evidence_match(), source_title=title)


async def _development_turn(monkeypatch, message: str, *, on: bool = True):
    from adelia.config import settings
    from adelia.enrichment.profile_service import ProfileFacts

    monkeypatch.setattr(settings, "development_signs_retrieval", on)
    monkeypatch.setattr(settings, "lay_query_expansion", False)
    monkeypatch.setattr(settings, "implicit_subject_expansion", False)
    facts = ProfileFacts(profile_id=None, display_name="Nora", date_of_birth=None,
                         sex="F", age_months=10)
    embedded: list[list[str]] = []
    users: list[str] = []
    found = [[_titled("Jugar, amar, compartir (UNICEF)")],
             [_titled("Desarrollo psicomotor y signos de alarma (AEPap)")]]

    async def fake_embed(batch):
        embedded.append(list(batch))
        return [[0.1] * 1024 for _ in batch]

    async def fake_evidence(*args, **kwargs):
        return found.pop(0) if found else []

    async def fake_stream(system, user, **kwargs):
        users.append(user)
        yield "Si a los 12 meses no gatea ni se desplaza, consúltalo [ev_2]."

    with patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts), \
         patch("adelia.services.chat_orchestrator.detect_temporal_intent", return_value=None), \
         patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks", return_value=[]), \
         patch("adelia.services.chat_orchestrator.embed_texts", fake_embed), \
         patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query", fake_evidence), \
         patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None, message=message))
    return events, embedded, users


async def test_a_milestone_worry_reaches_the_development_signs_and_the_card_goes_out(
    monkeypatch,
):
    from adelia.agent.development_signs import signs_query

    message = "no gatea y ya tiene 10 meses"
    events, embedded, users = await _development_turn(monkeypatch, message)

    assert embedded == [[message, signs_query(message)]]
    (user,) = users
    assert "signos de alarma (AEPap)" in user
    (final,) = [e for e in events if e.type == "final"]
    assert [c["title"] for c in final.evidence_citations] == [
        "Desarrollo psicomotor y signos de alarma (AEPap)"]


async def test_with_the_setting_off_the_agent_searches_as_before(monkeypatch):
    message = "no gatea y ya tiene 10 meses"
    _, embedded, _ = await _development_turn(monkeypatch, message, on=False)
    assert embedded == [[message]]


async def test_a_worry_that_is_not_development_is_searched_as_before(monkeypatch):
    message = "Tiene diarrea desde ayer y no quiere el biberón"
    _, embedded, _ = await _development_turn(monkeypatch, message)
    assert embedded == [[message]]


# --- F1 in production: who asks «¿Desde cuándo?» (the battery of 2026-12-26, 16:05) ------
#
# After #96 (route.still_missing) three first turns still got «¿Desde cuándo lo notas?» and
# «¿Come, duerme y juega como siempre?» with intent_via=model: «tiene 38,5 y esta muy
# llorona», «llora muchisimo todas las tardes y encoge las piernas», «le han salido granitos
# rojos en la cara». That round is not the classifier's. Whatever it says, route_node sends a
# named symptom to the search; the search found nothing for her sentence as written, and
# `decide` asked its round before a refusal (conversation.ask_when_nothing_found), with the
# intent_via the classifier left. On 2026-11-11 at 01:15 the same three turns show the
# classifier's "plan" and no source at all; since 21f2c2d her record no longer skips the
# round. These run the turn as production does: run_turn, the account search with its
# lexicon and its implicit subject (both on in production), the routing model's reply as it
# comes back. Only the embedding, the two pgvector searches and the providers are fakes.

FEVER_READING = "tiene 38,5 y esta muy llorona"
EVENING_COLIC = "llora muchisimo todas las tardes y encoge las piernas"
RED_SPOTS = "le han salido granitos rojos en la cara"

#: What the routing model may have written for them. The battery kept the questions, not
#: this; the first is what the scenarios recorded and what 2026-11-11 01:15 shows.
CLASSIFIER_SAYS = [
    '{"intent": "plan", "confidence": 0.9, "missing": []}',
    '{"intent": "clarify", "confidence": 0.8, "missing": ["duration", "symptom"]}',
    '{"intent": "plan", "confidence": 0.4, "missing": []}',
]


async def _first_turn(monkeypatch, message: str, classifier: str, *, months: int,
                      found_when: tuple[str, ...] = ()):
    """One /dashboard first turn. The library answers only a text that names one of
    `found_when`, as the corpus's fragments do («Tema: cómo reconocer la fiebre en un
    bebé»); her record always comes back, as the QA guest's did on every turn."""
    from adelia.agent.lay_terms import fold
    from adelia.config import settings
    from adelia.enrichment.profile_service import ProfileFacts
    from adelia.services.retrieval import RetrievedChunk

    for name, value in (("lay_query_expansion", True), ("implicit_subject_expansion", True),
                        ("development_signs_retrieval", False),
                        ("follow_up_own_search", False)):
        monkeypatch.setattr(settings, name, value)
    facts = ProfileFacts(profile_id=None, display_name="Lucía", date_of_birth=None,
                         sex="F", age_months=months)
    record = RetrievedChunk(
        chunk_id=uuid4(), document_id=uuid4(), user_id=uuid4(),
        content="Revisión de los 4 meses: peso y talla en su percentil.", parent_content=None,
        entity_ids=[], raw_quote_hint="Revisión de los 4 meses", page=None,
        embedding_distance=0.3)
    embedded: list[str] = []
    answered: list[str] = []
    finals: list[dict] = []

    async def fake_classifier(system, user, *, provider=None):
        return classifier

    async def fake_embed(batch):
        embedded.extend(batch)
        return [[1.0 if any(w in fold(t) for w in found_when) else 0.0] * 1024 for t in batch]

    async def fake_evidence(embedding, **kwargs):
        return [_titled("Su bebé tiene fiebre (AAP)")] if embedding and embedding[0] else []

    async def fake_stream(system, user, **kwargs):
        answered.append(user)
        yield "Ofrécele líquidos y vigila cómo está [ev_1]."

    with patch("adelia.agent.orchestrator.load_profile_facts", return_value=facts), \
         patch("adelia.agent.route._complete_json", fake_classifier), \
         patch("adelia.services.chat_orchestrator.detect_temporal_intent", return_value=None), \
         patch("adelia.services.chat_orchestrator.retrieve_relevant_chunks",
               return_value=[record]), \
         patch("adelia.services.chat_orchestrator.embed_texts", fake_embed), \
         patch("adelia.services.chat_orchestrator._retrieve_evidence_for_query", fake_evidence), \
         patch("adelia.services.chat_orchestrator._stream_llm_tokens", fake_stream):
        events = await _collect(run_turn(user_id=uuid4(), profile_id=None, message=message,
                                         on_final=finals.append))
    (final,) = finals
    return events, final, embedded, answered


@pytest.mark.parametrize("classifier", CLASSIFIER_SAYS)
@pytest.mark.parametrize("message, months", [
    (FEVER_READING, 10), (EVENING_COLIC, 1), (RED_SPOTS, 4)])
async def test_a_named_worry_the_search_misses_is_asked_by_decide_not_the_classifier(
    monkeypatch, message, months, classifier,
):
    events, final, _, answered = await _first_turn(monkeypatch, message, classifier,
                                                   months=months)
    # What the battery of 2026-12-26 recorded for all three, field by field.
    assert (final["kind"], final["intent"], final["intent_via"]) == ("clarify", "clarify",
                                                                     "model")
    assert final["missing"] == ["since_when", "general_state"]
    cards = [e.card for e in events if e.type == "card"]
    assert [c["id"] for c in cards] == ["clarify-since_when-general_state"]
    assert not answered
    # And where it came from, which the report could not say.
    assert final["asked_by"] == "decide"
    assert final["route_decision"]["via"] == "model"
    assert final["evidence"] == []


@pytest.mark.parametrize("classifier", CLASSIFIER_SAYS)
@pytest.mark.parametrize("message, months, corpus_word", [
    (FEVER_READING, 10, "fiebre"), (EVENING_COLIC, 1, "colico")])
async def test_a_reading_or_a_cry_with_the_legs_drawn_up_reaches_its_guides_first(
    monkeypatch, message, months, corpus_word, classifier,
):
    """The fix that #96 missed: her sentence names what she sees, the fragments name the
    condition. The mother's lexicon (on in production) now reads a temperature reading as
    a fever and a cry with the legs drawn up as an infant colic, and the first
    search, the one that runs while the classifier decides, carries the corpus's word."""
    from adelia.agent.lay_terms import fold

    events, final, embedded, answered = await _first_turn(
        monkeypatch, message, classifier, months=months, found_when=(corpus_word,))
    assert (final["kind"], final["intent"]) == ("answer", "plan")
    assert "asked_by" not in final
    assert not [e for e in events if e.type == "card"]
    assert len(answered) == 1
    widened = [t for t in embedded if corpus_word in fold(t)]
    assert len(widened) == 1 and widened[0].startswith(message + "\n")
