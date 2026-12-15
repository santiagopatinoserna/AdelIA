import json
import re
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sse_starlette.sse import EventSourceResponse

from adelia.auth import get_current_user_id, require_active_subscription
from adelia.enrichment.profile_service import ProfileNotFound, child_of, load_profile_facts
from adelia.schemas import ChatCitation, ChatRequest, ChatSessionDetailOut, ChatSessionOut
from adelia.services import usage
from adelia.services.chat_orchestrator import ChatEvent, answer_question_streaming
from adelia.services.chat_repo import (
    create_session,
    delete_session,
    get_session_with_messages,
    list_sessions,
    persist_message,
)


router = APIRouter(prefix="/chat", tags=["chat"])
# A turn is an LLM call; reading or deleting her own transcripts is not.
# The paywall (adelia/auth.require_active_subscription) is applied PER ROUTE,
# not on the APIRouter, so it covers what spends money and nothing else.
# Router-level it also covered the reads and the deletes: a mother who
# cancelled saw her baby's records, transcripts and briefings answer 402 and
# could not erase a single document. GDPR art. 15 (access), 17 (erasure) and
# 20 (portability) are not features one stops paying for.
PAID = Depends(require_active_subscription)

# Conversation memory passed to the LLM: last N turns, each truncated. Bounds
# prompt size; RAG context is re-retrieved fresh per question anyway.
HISTORY_MAX_MESSAGES = 12
HISTORY_MAX_CHARS_PER_MESSAGE = 2000


def _final_data(session_id: uuid.UUID, event: ChatEvent) -> dict:
    """Payload of the SSE ``final`` event: both citation namespaces.

    ``citations`` point at the user's own documents, ``evidence_citations``
    at the clinical guidelines/studies (already JSON-serialisable dicts from
    evidence_citations_for_response). The web chat renders one block per
    namespace; without the second key the evidence block never showed.
    """
    return {
        "session_id": str(session_id),
        "citations": [c.model_dump(mode="json") for c in event.citations],
        "evidence_citations": event.evidence_citations,
    }


@router.get("/sessions", response_model=list[ChatSessionOut])
async def list_chat_sessions(
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    return await list_sessions(user_id=user_id)


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailOut)
async def get_chat_session(
    session_id: uuid.UUID,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    detail = await get_session_with_messages(session_id=session_id, user_id=user_id)
    if detail is None:
        raise HTTPException(status_code=404)
    return detail


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat_session(
    session_id: uuid.UUID,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    ok = await delete_session(session_id=session_id, user_id=user_id)
    if not ok:
        raise HTTPException(status_code=404)
    return None


@router.post("", dependencies=[PAID])
async def post_chat(
    payload: ChatRequest,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    """SSE endpoint: streams ChatEvent JSON payloads back to the client."""
    # Whose record is read, settled before the stream and for the whole turn. An
    # id that is not hers, or of a child she deleted in another tab, is the same
    # opaque 404 as POST /agent/turn: it used to become "no profile", which every
    # reader takes as the whole account, and both siblings were read (review of
    # 2026-12-15).
    try:
        child = await child_of(user_id=user_id, profile_id=payload.profile_id)
    except ProfileNotFound:
        raise HTTPException(status_code=404, detail="Profile not found") from None
    # A guest's answers are counted apart from paying accounts' (services/usage).
    surface = await usage.surface_for_account(user_id, "chat")
    # How old the baby is, resolved once per turn. The answering path must not
    # open a session mid-stream, and without this the red-flag rule that
    # depends on age (under 3 months with a fever) can only fire when the
    # parent happens to write the age in the question itself. Resolved before
    # the session too: the session records this child (0024), so GET /today
    # can put the plan's "No olvides" line under the right sibling.
    facts = await load_profile_facts(user_id=user_id, profile_id=child)

    # Create or load session
    history: list[dict] = []
    if payload.session_id is None:
        new_session = await create_session(user_id=user_id, profile_id=child)
        session_id = new_session.id
    else:
        existing = await get_session_with_messages(
            session_id=payload.session_id, user_id=user_id
        )
        if existing is None:
            raise HTTPException(status_code=404)
        session_id = existing.id
        def _truncate(text: str) -> str:
            cut = text[:HISTORY_MAX_CHARS_PER_MESSAGE]
            # don't leave a half-open citation marker like '[ev_1' at the cut
            return re.sub(r"\[[^\]]*$", "", cut) if len(text) > len(cut) else cut

        history = [
            {"role": m.role, "content": _truncate(m.content)}
            for m in existing.messages[-HISTORY_MAX_MESSAGES:]
            if m.content
        ]

    # Persist user message before streaming begins. The turn's child becomes
    # the session's: a continued conversation about her sibling is his now.
    await persist_message(
        session_id=session_id,
        user_id=user_id,
        role="user",
        content=payload.question,
        citations=None,
        profile_id=child,
    )

    async def event_publisher():
        usage.set_surface(surface)
        assistant_content_parts: list[str] = []
        final_citations: list[ChatCitation] = []
        # session_id sent once at start; subsequent token events carry only content
        yield {
            "event": "start",
            "data": json.dumps({"session_id": str(session_id)}),
        }
        try:
            async for event in answer_question_streaming(
                user_id=user_id,
                question=payload.question,
                history=history,
                locale=payload.locale,
                age_months=facts.age_months,
                # The RESOLVED profile, not payload.profile_id: when the
                # client sends none, `child` is the default profile, and the
                # answer must be scoped to the same child whose age gated the
                # red flags (audit 4.1). Not `facts.profile_id`: a failed read
                # of her age must cost the age and nothing else.
                profile_id=child,
            ):
                if event.type == "token":
                    assistant_content_parts.append(event.content)
                    yield {
                        "event": "token",
                        "data": json.dumps({"content": event.content}),
                    }
                elif event.type == "final":
                    final_citations = event.citations
                    yield {
                        "event": "final",
                        "data": json.dumps(_final_data(session_id, event)),
                    }
                elif event.type == "error":
                    yield {
                        "event": "error",
                        "data": json.dumps({"content": event.content}),
                    }
        finally:
            # Persist assistant message even on partial failure
            assistant_content = "".join(assistant_content_parts)
            await persist_message(
                session_id=session_id,
                user_id=user_id,
                role="assistant",
                content=assistant_content,
                citations=final_citations,
            )

    return EventSourceResponse(event_publisher())
