"""`POST /agent/dictation`: her voice into text for the panel's field.

Point 3 of docs/specs/ADELIA_SIMPLE.md: the microphone of the one field is
Voxtral, not the browser's recognition, and the audio is not kept. It is
transcribed and dropped; what stays is the text she confirms by sending it.

No test here reaches a transcriber. `transcribe_audio` is replaced in every
case that gets that far, and the cases about a missing key blank the key: a
developer's .env can hold a real one, and CI holds none.
"""
from __future__ import annotations

import logging
from uuid import uuid4

import httpx
import pytest
import sqlalchemy as sa

from adelia import ratelimit
from adelia.config import settings
from adelia.db import AsyncSessionLocal
from adelia.models import BlobTombstone, Document, Observation, User
from adelia.routers import agent as agent_router
from adelia.services import usage
from adelia.storage import S3Storage

from tests.db_helpers import make_user
from tests.pg_gate import PG_AVAILABLE
from tests.test_audio_length import RECORDINGS, webm
from tests.test_auth import make_token

pytestmark = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")

#: Three seconds in the container Chrome writes. Not audio anyone could decode:
#: nothing here decodes it.
AUDIO = webm(3, pad=b" not really opus ")
SAID = "ha tomado 120 ml a las 10"


@pytest.fixture(autouse=True)
def _signed_selling_and_keyed(monkeypatch):
    """A known signing secret, a deployment that sells (or the paywall proves
    nothing) and a transcriber that looks configured without being reachable."""
    monkeypatch.setattr(settings, "auth_secret", "test-secret")
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_gate")
    monkeypatch.setattr(settings, "stt_provider", "mistral")
    monkeypatch.setattr(settings, "mistral_api_key", "not-a-key")


def _auth(user_id, mime: str | None = "audio/webm;codecs=opus") -> dict[str, str]:
    headers = {"Authorization": f"Bearer {make_token(str(user_id))}"}
    if mime:
        headers["Content-Type"] = mime
    return headers


class _Transcriber:
    """Stands where Voxtral is and remembers what it was handed."""

    def __init__(self, says: str = SAID, raises: Exception | None = None):
        self.says, self.raises, self.calls = says, raises, []

    async def __call__(self, body: bytes, mime_type: str, *, diarize: bool = False) -> str:
        self.calls.append({"bytes": len(body), "mime": mime_type, "diarize": diarize,
                           "surface": usage.current_surface()})
        if self.raises:
            raise self.raises
        return self.says


@pytest.fixture
def heard(monkeypatch) -> _Transcriber:
    fake = _Transcriber()
    monkeypatch.setattr(agent_router, "transcribe_audio", fake)
    return fake


async def _rows(user_id) -> dict[str, int]:
    async with AsyncSessionLocal() as session:
        return {
            "documents": await session.scalar(
                sa.select(sa.func.count()).select_from(Document)
                .where(Document.user_id == user_id)),
            "observations": await session.scalar(
                sa.select(sa.func.count()).select_from(Observation)
                .where(Observation.user_id == user_id)),
            "tombstones": await session.scalar(
                sa.select(sa.func.count()).select_from(BlobTombstone)
                .where(BlobTombstone.s3_key.like(f"users/{user_id}/%"))),
        }


async def test_her_voice_comes_back_as_text_and_nothing_of_it_is_kept(
        client, heard, monkeypatch, caplog):
    """The promise of the field: transcribed and dropped. No blob is written,
    no row of any kind appears under her account, and no log line carries what
    she said or the audio."""
    stored = []

    async def _put(self, key, body, content_type=None):
        stored.append(key)

    # Every writer of a blob goes through this one method (adelia/storage.py).
    monkeypatch.setattr(S3Storage, "put_object", _put)
    user_id = await make_user()
    caplog.set_level(logging.DEBUG)

    res = await client.post("/agent/dictation", content=AUDIO, headers=_auth(user_id))

    assert res.status_code == 200, res.text
    assert res.json() == {"text": SAID}
    # The whole recording, to the transcriber of the consultations, as one voice.
    assert heard.calls == [{"bytes": len(AUDIO), "mime": "audio/webm", "diarize": False,
                            "surface": "agent"}]
    assert stored == []
    assert await _rows(user_id) == {"documents": 0, "observations": 0, "tombstones": 0}
    assert SAID not in caplog.text and "not really opus" not in caplog.text


async def test_the_text_is_one_line_and_no_longer_than_a_turn(client, monkeypatch):
    long = _Transcriber(says="  ha comido\n\n bien   hoy  " + "y " * 4000)
    monkeypatch.setattr(agent_router, "transcribe_audio", long)

    res = await client.post("/agent/dictation", content=AUDIO, headers=_auth(await make_user()))

    text = res.json()["text"]
    assert text.startswith("ha comido bien hoy y y")
    # What comes back is a message she is about to send: the turn's own ceiling.
    turn_ceiling = agent_router.AgentTurnRequest.model_fields["message"].metadata[0].max_length
    assert len(text) == agent_router.DICTATION_MAX_CHARS == turn_ceiling


async def test_silence_is_an_empty_text_not_an_error(client, monkeypatch):
    monkeypatch.setattr(agent_router, "transcribe_audio", _Transcriber(says=""))
    res = await client.post("/agent/dictation", content=AUDIO, headers=_auth(await make_user()))
    assert (res.status_code, res.json()) == (200, {"text": ""})


async def test_without_a_session_nothing_is_transcribed(client, heard):
    res = await client.post("/agent/dictation", content=AUDIO,
                            headers={"Content-Type": "audio/webm"})
    assert res.status_code == 401
    assert heard.calls == []


async def test_a_lapsed_account_is_asked_to_subscribe_before_anything_is_spent(client, heard):
    lapsed = await make_user(subscription_status="none", created_days_ago=365)
    res = await client.post("/agent/dictation", content=AUDIO, headers=_auth(lapsed))
    assert res.status_code == 402
    assert heard.calls == []


async def test_a_guest_of_the_landing_dictates_and_is_counted_as_a_guest(client, heard):
    """The landing's guest uses the real panel (auth.user_has_access). Her
    seconds of audio are the demo's cost, counted apart from paying accounts'."""
    guest = await make_user()
    async with AsyncSessionLocal() as session:
        await session.execute(sa.update(User).where(User.id == guest).values(is_guest=True))
        await session.commit()

    res = await client.post("/agent/dictation", content=AUDIO, headers=_auth(guest))

    assert res.status_code == 200
    assert [call["surface"] for call in heard.calls] == ["guest"]


@pytest.mark.parametrize("mime", ["application/pdf", "video/mp4", "text/plain", None])
async def test_only_audio_is_dictation(client, heard, mime):
    res = await client.post("/agent/dictation", content=AUDIO,
                            headers=_auth(await make_user(), mime))
    assert res.status_code == 415
    assert heard.calls == []


async def test_a_recording_past_the_ceiling_is_refused_unheard(client, heard):
    """A consultation does not go through the dictation door: its place is the
    recorder, with the consent step and the deletion date."""
    user_id = await make_user()
    too_long = b"\0" * (agent_router.DICTATION_MAX_BYTES + 1)

    res = await client.post("/agent/dictation", content=too_long, headers=_auth(user_id))
    assert res.status_code == 413

    # And at the ceiling it passes: the limit is the one the constant names.
    at_limit = webm(3)
    at_limit += b"\xec" + (1 << 28 | (agent_router.DICTATION_MAX_BYTES - len(at_limit) - 5)
                           ).to_bytes(4, "big")
    at_limit += b"\0" * (agent_router.DICTATION_MAX_BYTES - len(at_limit))
    res = await client.post("/agent/dictation", content=at_limit, headers=_auth(user_id))
    assert res.status_code == 200
    assert [call["bytes"] for call in heard.calls] == [agent_router.DICTATION_MAX_BYTES]


async def test_the_ceiling_holds_when_the_length_is_not_declared(heard):
    """A chunked body carries no Content-Length. The bytes are counted as they
    arrive and the read stops at the ceiling."""
    seen = []

    class _Chunked:
        headers = {"content-type": "audio/webm"}

        async def stream(self):
            for _ in range(6):
                seen.append(1)
                yield b"\0" * (1024 * 1024)

    assert await agent_router._body_within(_Chunked(), agent_router.DICTATION_MAX_BYTES) is None
    # 2 MB fit, the third megabyte passes the ceiling, the fourth is never read.
    assert len(seen) == 3


async def test_two_minutes_are_the_servers_rule_too(client, heard):
    """Thirty-five minutes of Opus weighed under the 4 MB this route took, and the
    DPIA said two minutes: only the browser kept them (review of 2026-12-15)."""
    who = _auth(await make_user())
    consultation = webm(35 * 60)
    assert len(consultation) < agent_router.DICTATION_MAX_BYTES

    res = await client.post("/agent/dictation", content=consultation, headers=who)
    assert res.status_code == 413
    res = await client.post("/agent/dictation", content=webm(155), headers=who)
    assert res.status_code == 413
    assert heard.calls == []

    # What the browser sends when it stops by itself at two minutes.
    res = await client.post("/agent/dictation", content=webm(121), headers=who)
    assert res.status_code == 200


@pytest.mark.parametrize("name, mime", [
    ("chrome.webm", "audio/webm;codecs=opus"), ("apple.mp4", "audio/mp4"),
    ("fragments.mp4", "audio/mp4"), ("opus.ogg", "audio/ogg")])
async def test_every_browsers_recording_is_heard(client, heard, name, mime):
    res = await client.post("/agent/dictation", content=(RECORDINGS / name).read_bytes(),
                            headers=_auth(await make_user(), mime))
    assert (res.status_code, res.json()) == (200, {"text": SAID})


async def test_audio_that_does_not_say_how_long_it_is_goes_nowhere(client, heard):
    res = await client.post("/agent/dictation", content=b"ID3\x04" + b"\0" * 4000,
                            headers=_auth(await make_user(), "audio/mpeg"))
    assert res.status_code == 415
    assert heard.calls == []


async def test_a_recording_with_no_sound_in_it_costs_nothing(client, heard):
    empty = webm(1)[:webm(1).index(b"\x1f\x43\xb6\x75")]
    res = await client.post("/agent/dictation", content=empty, headers=_auth(await make_user()))
    assert (res.status_code, res.json()) == (200, {"text": ""})
    assert heard.calls == []


async def test_an_empty_recording_is_not_sent_to_the_transcriber(client, heard):
    res = await client.post("/agent/dictation", content=b"", headers=_auth(await make_user()))
    assert res.status_code == 422
    assert heard.calls == []


@pytest.mark.parametrize("provider, key", [("mistral", "mistral_api_key"),
                                           ("openai", "openai_api_key")])
async def test_an_instance_without_a_transcriber_says_so(client, heard, monkeypatch, provider, key):
    """A self-hosted instance with no key, and CI: 503, which the field turns
    into "escríbelo", and no call that could only fail."""
    monkeypatch.setattr(settings, "stt_provider", provider)
    monkeypatch.setattr(settings, key, "")
    res = await client.post("/agent/dictation", content=AUDIO, headers=_auth(await make_user()))
    assert res.status_code == 503
    assert heard.calls == []


@pytest.mark.parametrize("failure, status", [
    (RuntimeError("OpenAI sin créditos: recarga"), 503),
    (httpx.ConnectError("no route"), 502),
    (TimeoutError(), 502),
])
async def test_a_transcriber_that_fails_is_an_error_she_can_act_on(
        client, monkeypatch, caplog, failure, status):
    monkeypatch.setattr(agent_router, "transcribe_audio", _Transcriber(raises=failure))
    res = await client.post("/agent/dictation", content=AUDIO, headers=_auth(await make_user()))
    assert res.status_code == status
    # Never the upstream's words: an error body can quote what it was sent.
    assert res.json()["detail"] in ("Dictation is not available", "Dictation failed")


async def test_a_transcriber_that_hangs_is_cut(client, monkeypatch):
    import asyncio

    async def _hangs(body, mime_type, *, diarize=False):
        await asyncio.sleep(30)
        return "too late"

    monkeypatch.setattr(agent_router, "transcribe_audio", _hangs)
    monkeypatch.setattr(agent_router, "DICTATION_TIMEOUT_S", 0.05)
    res = await client.post("/agent/dictation", content=AUDIO, headers=_auth(await make_user()))
    assert res.status_code == 502


def test_dictation_has_its_own_minute_budget_and_leaves_the_turns_theirs():
    """Dictating a question and sending it are two requests. In one bucket a
    mother who dictates was stopped at her fifth question of the minute."""
    assert ratelimit._budget_for("POST", "/agent/dictation") == ("POST /agent/dictation", 12)
    assert ratelimit._budget_for("POST", "/agent/turn") == ("POST /agent", 10)

    ratelimit.reset()
    who = f"user:{uuid4()}"
    for _ in range(12):
        assert ratelimit.check("POST", "/agent/dictation", who, now=100.0)[0]
    assert not ratelimit.check("POST", "/agent/dictation", who, now=100.0)[0]
    # Twelve dictations spent none of her turns.
    assert ratelimit.check("POST", "/agent/turn", who, now=100.0)[0]
    ratelimit.reset()


# --- seconds a day (review of 2026-12-15) ----------------------------------------


@pytest.fixture
def day_ceiling(monkeypatch):
    """The limiter on (the suite turns it off), the per-minute budget out of the way."""
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(ratelimit, "check", lambda *args, **kwargs: (True, 0.0))
    ratelimit.reset()
    yield
    ratelimit.reset()


async def _guest():
    guest = await make_user()
    async with AsyncSessionLocal() as session:
        await session.execute(sa.update(User).where(User.id == guest).values(is_guest=True))
        await session.commit()
    return guest


async def test_an_account_has_a_day_of_dictation_and_not_more(
        client, heard, monkeypatch, day_ceiling):
    monkeypatch.setattr(agent_router, "DICTATION_DAY_SECONDS", 250)
    hers, other = await make_user(), await make_user()

    async def dictate(who):
        return await client.post("/agent/dictation", content=webm(100), headers=_auth(who))

    # The third starts with room left and is heard whole; the fourth is not sent.
    assert [(await dictate(hers)).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert len(heard.calls) == 3
    refused = await dictate(hers)
    assert 0 < int(refused.headers["Retry-After"]) <= 86_401
    # Another account's day is its own.
    assert (await dictate(other)).status_code == 200


async def test_a_guest_has_less_and_all_guests_share_a_ceiling(
        client, heard, monkeypatch, day_ceiling):
    """A guest costs a click, so five minutes each would be no limit at all."""
    monkeypatch.setattr(agent_router, "DICTATION_GUEST_DAY_SECONDS", 150)
    monkeypatch.setattr(agent_router, "DICTATION_GUESTS_DAY_SECONDS", 250)

    async def dictate(who):
        # The test-traffic header is no way past it (adelia/qa_traffic).
        return (await client.post("/agent/dictation", content=webm(100), headers={
            **_auth(who), "X-AdelIA-QA": "1"})).status_code

    first, second, third = await _guest(), await _guest(), await _guest()
    assert [await dictate(first) for _ in range(3)] == [200, 200, 429]
    assert await dictate(second) == 200
    assert await dictate(third) == 429, "her first dictation, and the demo's day is spent"
    # A mother with an account is not stopped by the demo's visitors.
    assert await dictate(await make_user()) == 200


async def test_a_recording_that_lies_pays_for_what_was_heard(
        client, monkeypatch, day_ceiling):
    """Its blocks say three seconds and the transcriber billed forty minutes."""
    async def bills(body, mime_type, *, diarize=False):
        usage.count("transcribe", "mistral", "voxtral-mini-latest", audio_seconds=2400)
        return SAID

    monkeypatch.setattr(agent_router, "transcribe_audio", bills)
    who = _auth(await make_user())
    res = await client.post("/agent/dictation", content=AUDIO, headers=who)
    assert res.status_code == 200
    res = await client.post("/agent/dictation", content=AUDIO, headers=who)
    assert res.status_code == 429
    await usage.drain()


def test_the_days_the_ceilings_name():
    assert agent_router.DICTATION_MAX_BYTES == 2 * 1024 * 1024
    assert agent_router.DICTATION_MAX_SECONDS == 150
    assert (agent_router.DICTATION_GUEST_DAY_SECONDS < agent_router.DICTATION_DAY_SECONDS
            < agent_router.DICTATION_GUESTS_DAY_SECONDS)
