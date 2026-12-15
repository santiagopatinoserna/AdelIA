from __future__ import annotations
import asyncio
import contextlib
import json
import logging
import math
import uuid
from typing import Annotated, Literal

import httpx
import openai
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sse_starlette.sse import EventSourceResponse

from adelia import ratelimit
from adelia.auth import get_current_user_id, require_active_subscription
from adelia.agent.events import AgentEvent
from adelia.agent.orchestrator import run_turn, turn_child
from adelia.agent.suggestions import build_suggestions
from adelia.config import settings
from adelia.enrichment import profile_service
from adelia.services import agent_thread, audio_length, dismissals, usage
from adelia.workers.transcribe import transcribe_audio

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agent", tags=["agent"])
# A turn is up to MAX_STEPS model calls plus a full RAG answer per tool call;
# the suggestion cards on the dashboard are a cheap read of her own state.
# The paywall (adelia/auth.require_active_subscription) is applied PER ROUTE,
# not on the APIRouter, so it covers what spends money and nothing else.
# Router-level it also covered the reads and the deletes: a mother who
# cancelled saw her baby's records, transcripts and briefings answer 402 and
# could not erase a single document. GDPR art. 15 (access), 17 (erasure) and
# 20 (portability) are not features one stops paying for.
PAID = Depends(require_active_subscription)

# Conversation memory the browser is allowed to hand back. The same numbers
# routers/chat.py:30-31 has always used — the comment here used to claim it
# "mirrors" chat.py while carrying 24 x 4000, four times chat's 12 x 2000, on
# the endpoint whose loop re-sends the whole transcript up to MAX_STEPS times
# per turn (~96.000 characters per step, now ~24.000).
HISTORY_MAX_MESSAGES = 12
HISTORY_MAX_CHARS_PER_MESSAGE = 2000

# The anti-abuse ceiling, deliberately far above the cap: past it the request
# is refused, below it the excess is TRIMMED, never refused. The bounds used
# to reject with 422 at exactly the cap while the shipped web client sent the
# entire React transcript untrimmed, so the dashboard agent died silently on
# the 13th exchange — streamAgent threw, the canvas swallowed it, and the
# parent watched an empty bubble for the rest of the session. chat.py does the
# opposite and truncates (`existing.messages[-HISTORY_MAX_MESSAGES:]`), which
# is also what orchestrator.sanitize_history was already written to do.
HISTORY_HARD_LIMIT_MESSAGES = HISTORY_MAX_MESSAGES * 8
HISTORY_HARD_LIMIT_CHARS = HISTORY_MAX_CHARS_PER_MESSAGE * 8

#: What one dictation may weigh. The panel stops the microphone at two minutes
#: (web hooks/use-voxtral-dictation.ts) and records at about 32 kbit/s, half a megabyte;
#: Safari's AAC can be four times that, and still fits.
DICTATION_MAX_BYTES = 2 * 1024 * 1024
#: And how long it may last, read from the recording itself (services/audio_length):
#: the two minutes of the browser and some slack for a phone that is slow to stop.
#: The two minutes were only the browser's until the review of 2026-12-15: in the
#: 4 MB this route took fit 35 minutes of Opus, a whole consultation through the
#: cheap door, whose place is the recorder with its consent step.
DICTATION_MAX_SECONDS = 150
#: Seconds of audio an account dictates a day before the field asks her to type:
#: half an hour, some two hundred sentences, about ten cents at Mistral's price.
#: A guest of the landing has five minutes, and all of them together two hours:
#: an identity costs her a click (routers/guest), so her own ceiling is not one.
#:
#: Kept in the limiter's memory (ratelimit.check_window) and not in
#: services/usage, which counts calls without ever knowing whose they were, as the
#: privacy policy promises. A restart forgets it; the two ceilings above do not.
#: Decided on 2026-12-15 (question 44): the API is one process, so one memory
#: holds every account's day (tests/test_ratelimit keeps that premise).
DICTATION_DAY_SECONDS = 30 * 60
DICTATION_GUEST_DAY_SECONDS = 5 * 60
DICTATION_GUESTS_DAY_SECONDS = 2 * 3600
DAY_S = 86_400.0
#: She is holding the phone waiting for her own sentence. Past this the field
#: says it could not hear her and she types it.
DICTATION_TIMEOUT_S = 45.0
#: The same ceiling as `AgentTurnRequest.message`: what comes back is a message
#: she is about to send.
DICTATION_MAX_CHARS = 4000


class CardAction(BaseModel):
    intent: str
    tool_name: str | None = None
    tool_args: dict | None = None

class AgentMessage(BaseModel):
    """One prior turn. `system` is not a value a client may send: the system
    prompt is rebuilt server-side on every turn (agent/orchestrator)."""

    role: Literal["user", "assistant"]
    content: str = Field(max_length=HISTORY_HARD_LIMIT_CHARS)

    @field_validator("content")
    @classmethod
    def _truncate(cls, v: str) -> str:
        return v[:HISTORY_MAX_CHARS_PER_MESSAGE]

class Clarification(BaseModel):
    """Her answer to a clarify card (AGENT_GRAPH step 3): the button's value.
    Checked against the buttons the API wrote (answer_contract)."""

    field: Literal["age", "temperature", "nursery_time", "since_when", "social_signals",
                   "general_state"]
    value: str = Field(min_length=1, max_length=16)


class AgentTurnRequest(BaseModel):
    message: str = Field(default="", max_length=4000)
    #: Present when she pressed a clarify button: `message` is the question
    #: again, and this is the value she chose.
    clarification: Clarification | None = None
    #: A card with two questions (agent/conversation, 2026-11-09): both answers,
    #: in the card's order. One round, so never more than two.
    clarifications: list[Clarification] | None = Field(default=None, max_length=2)
    profile_id: uuid.UUID | None = None
    locale: str = "es"
    card_action: CardAction | None = None
    history: list[AgentMessage] | None = Field(
        default=None, max_length=HISTORY_HARD_LIMIT_MESSAGES
    )
    #: The stored conversation this turn continues (services/agent_thread);
    #: the `start` frame hands it to the browser on the first turn.
    thread_id: uuid.UUID | None = None

    @field_validator("history")
    @classmethod
    def _keep_last(cls, v: list[AgentMessage] | None) -> list[AgentMessage] | None:
        return v[-HISTORY_MAX_MESSAGES:] if v else v

def _map_event(event: AgentEvent) -> dict:
    if event.type == "token":
        return {"event": "token", "data": json.dumps({"content": event.content})}
    if event.type == "tool_call":
        return {"event": "tool_call", "data": json.dumps({"tool_name": event.tool_name})}
    if event.type == "card":
        return {"event": "card", "data": json.dumps({"card": event.card})}
    if event.type == "error":
        return {"event": "error", "data": json.dumps({"content": event.content})}
    if event.type == "status":
        return {"event": "status",
                "data": json.dumps({"stage": event.content, "sources": event.sources})}
    # The terminal frame carries both citation namespaces (audit 3.7): the
    # canvas needs them to draw the source card under the answer, and until
    # it had them every [ev_N] the model wrote was an orphan marker.
    return {
        "event": "final",
        "data": json.dumps(
            {
                "citations": event.citations,
                "evidence_citations": event.evidence_citations,
            }
        ),
    }

@router.post("/turn", dependencies=[PAID])
async def post_turn(payload: AgentTurnRequest,
                    request: Request,
                    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)]):
    card_action = payload.card_action.model_dump() if payload.card_action else None
    # A `generar_briefing` confirm runs briefing_orchestrator.run inline
    # (agent/orchestrator._run_write_tool), the very 5-stage pipeline
    # ratelimit.py caps at 6/min on POST /briefings. Entering through here it
    # was reachable 20 times a minute, so the narrower budget was bypassable
    # by picking the other door. Charge the same bucket.
    if (
        card_action
        and card_action.get("intent") == "confirm"
        and card_action.get("tool_name") == "generar_briefing"
    ):
        identity = ratelimit.identity_for(request)
        allowed, retry_after = ratelimit.check("POST", "/briefings", identity)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(int(retry_after) + 1)},
            )
    history = [m.model_dump() for m in payload.history] if payload.history else None

    # The child of the turn must be a live profile of this account, checked here
    # and not left to the turn. `run_turn` reads a profile that does not resolve
    # as "no age known" and carried on with the id the browser sent: a note was
    # then written under another account's child, or under a child she had just
    # deleted in another tab (the chip stays until the layout reloads), and she
    # saw "Anotado" for a line no Historial would show again. Same check, same
    # opaque 404, as the upload route. The id is the card's when she is
    # confirming one (orchestrator.turn_child): it comes back from the browser.
    # With none sent it is her default child, resolved here too, so a failed read
    # inside the turn cannot leave it on the whole account.
    try:
        profile_id = await profile_service.child_of(
            user_id=user_id, profile_id=turn_child(payload.profile_id, card_action))
    except profile_service.ProfileNotFound:
        raise HTTPException(status_code=404, detail="Profile not found") from None

    # A conversation is about the child of its first turn (services/agent_thread):
    # for another one this turn opens its own, and what was said of the first
    # is not handed to the model as hers.
    continued = payload.thread_id
    if await agent_thread.about_another_child(
            user_id=user_id, thread_id=continued, profile_id=profile_id):
        continued, history = None, None

    # A guest's turns are counted apart from paying accounts' (services/usage).
    surface = await usage.surface_for_account(user_id, "agent")

    async def event_publisher():
        usage.set_surface(surface)
        # The browser's thread when it has one. A first stored turn opens one,
        # and the `thread` frame after `final` hands its id back.
        thread_id = continued
        yield {"event": "start", "data": json.dumps(
            {"thread_id": str(thread_id) if thread_id else None})}
        clarification = payload.clarification.model_dump() if payload.clarification else None
        clarifications = (
            [c.model_dump() for c in payload.clarifications] if payload.clarifications else None
        )
        answer: list[str] = []
        final: AgentEvent | None = None
        failed = False
        async for event in run_turn(user_id=user_id, profile_id=profile_id,
                                    message=payload.message, card_action=card_action,
                                    history=history, locale=payload.locale,
                                    clarification=clarification,
                                    clarifications=clarifications):
            if event.type == "token":
                answer.append(event.content)
            elif event.type == "final":
                final = event
            elif event.type == "error":
                failed = True
            yield _map_event(event)
        if failed:
            return
        try:
            stored = await agent_thread.record_turn(
                user_id=user_id, thread_id=thread_id, profile_id=profile_id,
                message=None if clarification or clarifications else payload.message,
                answer="".join(answer),
                citations=final.citations if final else [],
                evidence_citations=final.evidence_citations if final else [],
            )
        except Exception:  # noqa: BLE001 — she has her answer; storing it is second
            logger.exception("agent turn not stored for user %s", user_id)
            return
        if stored is not None and stored != thread_id:
            yield {"event": "thread", "data": json.dumps({"thread_id": str(stored)})}

    return EventSourceResponse(event_publisher())

def _stt_configured() -> bool:
    """Whether a speech-to-text provider has a key. Asked before the audio is
    read: an instance without one answers 503 and the panel says to type."""
    if settings.stt_provider == "mistral":
        return bool(settings.mistral_api_key)
    return bool(settings.openai_api_key)


async def _body_within(request: Request, limit: int) -> bytes | None:
    """The request body, or None as soon as it passes `limit`.

    Read from the wire and counted as it arrives. A multipart `UploadFile` is
    parsed whole before the route runs and spooled to a temporary file past
    one megabyte: the ceiling would be checked after the disk had taken
    everything, and the audio would have touched a disk at all.
    """
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _spend_dictation(user_id: uuid.UUID, surface: str, seconds: float) -> None:
    """Take `seconds` from today's dictation, or 429 when it was already spent."""
    if not settings.rate_limit_enabled:
        return
    budgets = [(f"user:{user_id}", DICTATION_DAY_SECONDS)]
    if surface == "guest":
        budgets = [(f"user:{user_id}", DICTATION_GUEST_DAY_SECONDS),
                   ("guests", DICTATION_GUESTS_DAY_SECONDS)]
    for identity, budget in budgets:
        allowed, retry_after = ratelimit.check_window(
            "dictation-day", identity, budget, DAY_S, cost=math.ceil(seconds))
        if not allowed:
            raise HTTPException(status_code=429, detail="Dictation budget spent for today",
                                headers={"Retry-After": str(int(retry_after) + 1)})


@router.post("/dictation", dependencies=[PAID])
async def post_dictation(
    request: Request,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
) -> dict[str, str]:
    """Her voice into text for the panel's field, and nothing else.

    Point 3 of docs/specs/ADELIA_SIMPLE.md: one field for everything, and the
    microphone in it is Voxtral, the transcriber of the consultation recordings
    and of the Telegram voice notes (workers/transcribe). The browser's own
    recognition, which the field used until 2026-12-14, sent her voice to
    whoever makes the browser, under a policy that named neither Google nor
    Apple, and did not exist at all in Firefox.

    The audio is the request body itself (`Content-Type: audio/...`), not a
    form. It is not kept: it lives in this request's memory, goes to the
    transcriber and is dropped with the request. No blob, no document, no
    row, no temporary file, no log line with what she said. What stays is the
    text she then reads in the field and chooses to send
    (privacy.retentionBody says so, and tests/test_agent_dictation.py holds
    it to that).

    Paid like a turn: it spends. Its own minute budget in ratelimit.py, so
    dictating a question does not eat the turn that sends it, and a ceiling of
    seconds a day. No profile: the text belongs to no child until she sends it,
    and the turn checks whose it is.

    Nothing is sent to the transcriber before its length is known and fits: a
    file that does not say how long it is gets a 415, like one that is not audio.
    """
    mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if not mime.startswith("audio/"):
        raise HTTPException(status_code=415, detail="Dictation must be audio")
    if not _stt_configured():
        raise HTTPException(status_code=503, detail="Dictation is not available")
    body = await _body_within(request, DICTATION_MAX_BYTES)
    if body is None:
        raise HTTPException(
            status_code=413, detail=f"Dictation exceeds {DICTATION_MAX_BYTES // 1024 ** 2} MB")
    if not body:
        raise HTTPException(status_code=422, detail="Empty audio")
    seconds = audio_length.seconds(body)
    if seconds is None:
        raise HTTPException(status_code=415, detail="Dictation must be a browser recording")
    if seconds > DICTATION_MAX_SECONDS:
        raise HTTPException(
            status_code=413, detail=f"Dictation exceeds {DICTATION_MAX_SECONDS} seconds")
    if seconds == 0:
        return {"text": ""}  # no sound in it: what the transcriber would say, for nothing

    surface = await usage.surface_for_account(user_id, "agent")
    _spend_dictation(user_id, surface, seconds)
    try:
        with usage.surface(surface), usage.metered() as meter:
            text = await asyncio.wait_for(
                transcribe_audio(body, mime, diarize=False), DICTATION_TIMEOUT_S)
    except RuntimeError as exc:
        # A configuration error of the transcriber (no key, no credit, a
        # non-European project): nothing a retry of hers can fix.
        logger.error("dictation unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="Dictation is not available") from exc
    except (httpx.HTTPError, openai.OpenAIError, TimeoutError) as exc:
        # The class of the failure and never its text: an upstream error body
        # can quote what it was sent.
        logger.warning("dictation failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Dictation failed") from exc
    # A recording that lies about its length pays for what was really heard.
    heard = sum(call["audio_seconds"] for call in meter.calls)
    if heard > math.ceil(seconds):
        with contextlib.suppress(HTTPException):  # over budget: the next one hears it
            _spend_dictation(user_id, surface, heard - math.ceil(seconds))
    return {"text": " ".join(text.split())[:DICTATION_MAX_CHARS]}


@router.get("/suggestions")
async def get_suggestions(user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
                          profile_id: uuid.UUID | None = None, locale: str = "es"):
    return {"cards": await build_suggestions(user_id=user_id, profile_id=profile_id, locale=locale)}


class DismissRequest(BaseModel):
    key: str = Field(pattern=dismissals.KEY_PATTERN)


@router.post("/suggestions/dismiss", status_code=204)
async def dismiss_suggestion(payload: DismissRequest,
                             user_id: Annotated[uuid.UUID, Depends(get_current_user_id)]) -> None:
    """She closed a card: it does not come back, here or on another device.

    "La barra de conectar a Telegram nunca desaparece" (2026-11-09). Not behind
    the paywall, like the suggestions it silences.
    """
    await dismissals.dismiss(user_id, payload.key)


@router.get("/thread")
async def get_thread(user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
                     profile_id: uuid.UUID | None = None):
    """The conversation she is in, to pick it up after a reload (null when none).

    Not behind the paywall, like the suggestions: it reads her own record.
    """
    return {"thread": await agent_thread.latest_thread(user_id=user_id, profile_id=profile_id)}
