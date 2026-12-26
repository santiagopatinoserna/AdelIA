from adelia.routers.agent import _map_event
from adelia.agent.events import AgentEvent

def test_map_token():
    ev = _map_event(AgentEvent(type="token", content="hi"))
    assert ev["event"] == "token"
    assert '"hi"' in ev["data"]

def test_map_card():
    ev = _map_event(AgentEvent(type="card", card={"type": "lab", "id": "l1", "payload": {}, "actions": []}))
    assert ev["event"] == "card"
    assert '"lab"' in ev["data"]

def test_map_final():
    assert _map_event(AgentEvent(type="final"))["event"] == "final"


# --- a card with two questions (2026-11-09) ---------------------------------------

import pytest  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from adelia.routers.agent import AgentTurnRequest  # noqa: E402
from tests.test_agent_history_guard import auth_headers  # noqa: E402,F401  (fixture)


def test_a_two_question_card_sends_both_answers():
    payload = AgentTurnRequest.model_validate({
        "message": "Mi bebé en la guardería se queda en una esquina",
        "clarifications": [{"field": "nursery_time", "value": "lt1m"},
                           {"field": "social_signals", "value": "all"}],
    })
    assert [c.field for c in payload.clarifications] == ["nursery_time", "social_signals"]


@pytest.mark.parametrize("answers", [
    [{"field": "weight", "value": "7"}],
    [{"field": "since_when", "value": "x" * 17}],
    [{"field": "since_when", "value": "days"}] * 3,
])
def test_an_answer_we_never_asked_for_is_refused(answers):
    with pytest.raises(ValidationError):
        AgentTurnRequest.model_validate({"message": "x", "clarifications": answers})


@pytest.mark.usefixtures("auth_headers")
async def test_both_answers_reach_the_graph(client):
    from unittest.mock import patch

    seen: dict = {}

    async def _fake_run_turn(**kwargs):
        seen.update(kwargs)
        yield AgentEvent(type="final", citations=[], evidence_citations=[])

    with patch("adelia.routers.agent.run_turn", _fake_run_turn):
        resp = await client.post("/agent/turn", headers={"Authorization": "Bearer dummy"}, json={
            "message": "q", "clarifications": [{"field": "since_when", "value": "days"},
                                               {"field": "general_state", "value": "no"}],
        })
    assert resp.status_code == 200, resp.text
    assert seen["clarifications"] == [{"field": "since_when", "value": "days"},
                                      {"field": "general_state", "value": "no"}]


def test_map_status():
    """What the panel shows while it waits (agent-canvas.tsx)."""
    import json as _json

    ev = _map_event(AgentEvent(type="status", content="writing", sources=3))
    assert ev["event"] == "status"
    assert _json.loads(ev["data"]) == {"stage": "writing", "sources": 3}


# --- whose turn it is (review of the #83-#86 stack, 2026-12-14) -------------------


async def test_a_turn_for_a_profile_that_is_not_hers_is_refused(client, monkeypatch):
    """POST /agent/turn took any `profile_id`: another account's child, or one she
    had deleted in another tab while this one kept its chip. The turn then ran
    with no age known and the note was written under that id, where no Historial
    would show it again. 404 at the door, like the upload route, and the same for
    the child a confirmation card carries (the card comes back from the browser)."""
    from datetime import datetime, timezone
    from unittest.mock import patch

    from adelia.config import settings
    from adelia.db import AsyncSessionLocal
    from adelia.models import Profile
    from tests.db_helpers import make_user
    from tests.pg_gate import PG_AVAILABLE
    from tests.test_auth import make_token

    if not PG_AVAILABLE:
        pytest.skip("needs Postgres")
    monkeypatch.setattr(settings, "auth_secret", "test-secret")
    user_id, other = await make_user(), await make_user()
    async with AsyncSessionLocal() as session:
        hers = Profile(user_id=user_id, display_name="Nora", relationship="child",
                       is_default=True)
        gone = Profile(user_id=user_id, display_name="Adel", relationship="child",
                       deleted_at=datetime.now(timezone.utc))
        theirs = Profile(user_id=other, display_name="Leo", relationship="child",
                         is_default=True)
        session.add_all([hers, gone, theirs])
        await session.commit()
        ids = {"hers": str(hers.id), "gone": str(gone.id), "theirs": str(theirs.id)}

    ran: list = []

    async def _fake_run_turn(**kwargs):
        ran.append(kwargs["profile_id"])
        yield AgentEvent(type="final", citations=[], evidence_citations=[])

    headers = {"Authorization": f"Bearer {make_token(str(user_id))}"}
    card = {"intent": "confirm", "tool_name": "registrar_observacion",
            "tool_args": {"kind": "note", "text": "x", "profile_id": ids["theirs"]}}
    with patch("adelia.routers.agent.run_turn", _fake_run_turn):
        for body in ({"message": "q", "profile_id": ids["theirs"]},
                     {"message": "q", "profile_id": ids["gone"]},
                     {"message": "", "profile_id": ids["hers"], "card_action": card}):
            res = await client.post("/agent/turn", headers=headers, json=body)
            assert res.status_code == 404, body
        assert ran == []
        ok = await client.post("/agent/turn", headers=headers,
                               json={"message": "q", "profile_id": ids["hers"]})
        assert ok.status_code == 200
    assert [str(p) for p in ran] == [ids["hers"]]
