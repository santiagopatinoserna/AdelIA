"""A stored conversation is about one child: the one of its first turn.

Santiago, 2026-12-15 (question 34). `record_turn` wrote the child of the last
turn on the conversation, so a mother who asked about Nora, tapped her brother's
chip and asked one thing more found the whole conversation under his name the
next morning, and nothing under hers. The model got it the same way: what was
said of one child, as context for a question about the other.
"""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest
import sqlalchemy as sa

from adelia.agent.orchestrator import AgentEvent
from adelia.db import AsyncSessionLocal
from adelia.main import app
from adelia.models import ChatMessage, ChatSession, Profile
from adelia.services import agent_thread

from tests.db_helpers import make_user
from tests.pg_gate import PG_AVAILABLE

pytestmark = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")


async def _child(user_id, name, *, default=False):
    async with AsyncSessionLocal() as session:
        profile = Profile(user_id=user_id, display_name=name, relationship="child",
                          is_default=default)
        session.add(profile)
        await session.commit()
        return profile.id


async def _turn(user_id, child, message, thread=None):
    return await agent_thread.record_turn(
        user_id=user_id, thread_id=thread, profile_id=child, message=message,
        answer=f"sobre {message}", citations=[], evidence_citations=[])


async def _thread(user_id, child):
    found = await agent_thread.latest_thread(user_id=user_id, profile_id=child)
    return found and (found["id"], [m["content"] for m in found["messages"] if m["role"] == "user"])


async def test_a_turn_about_another_child_opens_a_conversation_of_its_own():
    user_id = await make_user()
    nora, adel = await _child(user_id, "Nora", default=True), await _child(user_id, "Adel")
    hers = await _turn(user_id, nora, "los cólicos")
    assert await _turn(user_id, nora, "y por la noche", hers) == hers
    his = await _turn(user_id, adel, "la guardería", hers)
    assert his != hers
    # Back to her, with the id the browser still has of either one.
    assert await _turn(user_id, nora, "ya duerme", hers) == hers
    assert await _turn(user_id, adel, "come solo", his) == his
    assert await _thread(user_id, nora) == (
        str(hers), ["los cólicos", "y por la noche", "ya duerme"])
    assert await _thread(user_id, adel) == (str(his), ["la guardería", "come solo"])


async def test_a_conversation_with_no_child_takes_the_first_one_it_is_about():
    """Her first question came before she registered the baby: it is not split in
    two when she does, and from then on it is that child's."""
    user_id = await make_user()
    before = await _turn(user_id, None, "¿cómo empiezo?")
    nora, adel = await _child(user_id, "Nora", default=True), await _child(user_id, "Adel")
    assert await _turn(user_id, nora, "ya la he apuntado", before) == before
    assert await _turn(user_id, None, "gracias", before) == before
    assert await _turn(user_id, adel, "y él", before) != before
    assert (await _thread(user_id, nora))[1] == ["¿cómo empiezo?", "ya la he apuntado", "gracias"]


async def test_another_accounts_conversation_says_nothing_about_its_child():
    mine, hers = await make_user(), await make_user()
    nora, theirs = await _child(mine, "Nora", default=True), await _child(hers, "Leo")
    thread = await _turn(hers, theirs, "los cólicos")
    assert await agent_thread.about_another_child(
        user_id=mine, thread_id=thread, profile_id=nora) is False
    assert await _turn(mine, nora, "hola", thread) != thread


async def test_the_model_gets_nothing_of_the_other_childs_conversation(client):
    """Through POST /agent/turn: the browser sends the thread and the history of
    the conversation on screen, whoever the child is now."""
    from adelia.auth import get_current_user_id, require_active_subscription

    user_id = await make_user()
    nora, adel = await _child(user_id, "Nora", default=True), await _child(user_id, "Adel")
    hers = await _turn(user_id, nora, "los cólicos")
    seen: list = []

    async def fake_turn(**kwargs):
        seen.append((kwargs["profile_id"], kwargs["history"]))
        yield AgentEvent(type="token", content="vale")
        yield AgentEvent(type="final")

    history = [{"role": "user", "content": "los cólicos"},
               {"role": "assistant", "content": "sobre los cólicos"}]

    async def post(child):
        resp = await client.post("/agent/turn", json={
            "message": "¿y la fiebre?", "profile_id": str(child), "thread_id": str(hers),
            "history": history})
        assert resp.status_code == 200
        return [json.loads(line[6:]) for block in resp.text.replace("\r", "").split("\n\n")
                if "event: thread" in block for line in block.splitlines()
                if line.startswith("data: ")]

    app.dependency_overrides[get_current_user_id] = lambda: user_id
    app.dependency_overrides[require_active_subscription] = lambda: user_id
    try:
        with patch("adelia.routers.agent.run_turn", fake_turn):
            assert await post(nora) == []  # hers goes on, with its history
            (frame,) = await post(adel)
    finally:
        app.dependency_overrides.clear()
    assert seen == [(nora, history), (adel, None)]
    assert frame["thread_id"] != str(hers)
    async with AsyncSessionLocal() as session:
        chats = (await session.execute(
            sa.select(ChatSession.profile_id, sa.func.count(ChatMessage.id))
            .join(ChatMessage, ChatMessage.session_id == ChatSession.id)
            .where(ChatSession.user_id == user_id).group_by(ChatSession.profile_id))).all()
    assert dict(map(tuple, chats)) == {nora: 4, adel: 2}
