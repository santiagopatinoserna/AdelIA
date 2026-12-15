import asyncio
import io
import logging
import pathlib
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated
from urllib.parse import quote

import sqlalchemy as sa
import httpx
from botocore.exceptions import ClientError, EndpointConnectionError
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, status, Query, Response
from anthropic import APIError as AnthropicAPIError
from anthropic import APIStatusError as AnthropicStatusError
from mistralai.client.errors import MistralError
from openai import APIError as OpenAIAPIError
from pydantic import BaseModel, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from adelia.auth import get_current_user_id, require_active_subscription
from adelia.body_limit import capped_route
from adelia.config import settings
from adelia.db import AsyncSessionLocal, get_db
from adelia.enrichment import profile_service
from adelia.models import BlobTombstone, Chunk, ConsentEvent, Document, Entity, Profile
from adelia.schemas import DocumentOut, ExtractedEntity, ExtractionReport, derive_status
from adelia.services import briefing_repo, usage
from adelia.services.scope import Scope
from adelia.storage import BLOB_KEY_PREFIX, NO_FILE_FLAGS, S3Storage
from adelia.workers.chunker import ChunkConfig, chunk_hierarchical
from adelia.workers.embed import embed_texts
from adelia.workers.extract import extract_entities, locate_quote
from adelia.workers.ocr import extract_text_from_pdf
from adelia.workers.summarize import (
    CUT_LINE,
    drop_cut_sentence,
    mark_cut,
    summarize_consultation,
)
from adelia.workers.transcribe import transcribe_audio

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB — Mistral OCR limit
TOO_BIG = "File exceeds 50 MB limit"
# The file and the rest of its form: part headers and half a dozen short fields.
MAX_UPLOAD_FORM_BYTES = MAX_UPLOAD_BYTES + 64 * 1024

router = APIRouter(prefix="/documents", tags=["documents"],
                   route_class=capped_route(MAX_UPLOAD_FORM_BYTES, TOO_BIG))
# Uploading is what costs: it runs Mistral OCR / Voxtral on our key. Listing,
# reading and deleting cost nothing and are the parent's own data.
# The paywall (adelia/auth.require_active_subscription) is applied PER ROUTE,
# not on the APIRouter, so it covers what spends money and nothing else.
# Router-level it also covered the reads and the deletes: a mother who
# cancelled saw her baby's records, transcripts and briefings answer 402 and
# could not erase a single document. GDPR art. 15 (access), 17 (erasure) and
# 20 (portability) are not features one stops paying for.
PAID = Depends(require_active_subscription)
storage = S3Storage()

ALLOWED_MIME = {
    "application/pdf", "image/png", "image/jpeg",
    "audio/mpeg", "audio/wav", "audio/webm", "audio/mp4",
    "audio/ogg", "audio/x-m4a", "audio/flac",
}

VALID_SOURCES = {"web", "manual", "consulta"}


def normalize_mime(content_type: str | None) -> str:
    """MediaRecorder emits 'audio/webm;codecs=opus' — compare/store bare type."""
    return (content_type or "").split(";")[0].strip()


# Confidence threshold below which an extracted entity is flagged for human review.
# Per spec section 6.1: low-confidence entities should not auto-populate briefings
# without verification.
NEEDS_REVIEW_CONFIDENCE_THRESHOLD = 0.7

AUDIO_MIME_PREFIXES = ("audio/",)


def _is_audio(mime_type: str) -> bool:
    return any(mime_type.startswith(prefix) for prefix in AUDIO_MIME_PREFIXES)


# ---------------------------------------------------------------------------
# Audio retention (DPIA: the recording is a means to a transcript, never an
# archive). Two windows, and the tombstone is now written AT UPLOAD, not at
# the end of the pipeline:
#
#   AUDIO_GRACE_UNPROCESSED  the upload-time value. If the container dies
#                            mid-pipeline the blob still expires; before
#                            this, an interrupted consulta left the audio of
#                            a real appointment in MinIO forever, with no
#                            row anywhere recording that it existed.
#   AUDIO_GRACE_PROCESSED    brought forward once transcription succeeds:
#                            the text is stored, the audio is redundant.
#
# The 7-day figure is the one the DPIA already justifies ("gracia de 7 días
# solo para permitir un reintento manual"), so the worst case goes from
# "forever" to a window the approved assessment covers.
# ---------------------------------------------------------------------------
AUDIO_GRACE_UNPROCESSED = timedelta(days=7)
AUDIO_GRACE_PROCESSED = timedelta(hours=48)


async def schedule_audio_deletion(session, s3_key: str, grace: timedelta) -> None:
    """Put the blob on the deletion clock at now + grace, or leave an earlier date.

    One statement, so the rule holds for every caller and against the hourly
    sweep: a new key gets its row, an existing date only ever comes forward
    (LEAST), and the NULL an erasure wrote (delete now) is never given a date
    back. Until 2026-12-14 this was a merge() at now + grace whatever the row
    said, while this docstring already promised "only ever brings the date
    forward": a consultation that failed on day 0 and was retried on day 6 moved
    its deletion from day 7 to day 13, and each retry after that bought the
    audio another week the DPIA does not have.
    """
    due = datetime.now(timezone.utc) + grace
    insert = pg_insert(BlobTombstone).values(s3_key=s3_key, not_before=due)
    await session.execute(
        insert.on_conflict_do_update(
            index_elements=[BlobTombstone.s3_key],
            set_={"not_before": sa.func.least(BlobTombstone.not_before,
                                              insert.excluded.not_before)},
            where=BlobTombstone.not_before.is_not(None),
        )
    )


# Transient-failure retry for external API stages (Mistral OCR/extract/embed,
# Whisper, and Claude for extract/summary with LLM_PROVIDER=anthropic).
# Bounded in-process backoff, the v0.1.1 alternative to a Celery queue.
# Tests can shrink RETRY_DELAYS to keep runs fast.
RETRY_DELAYS: tuple[float, ...] = (1.0, 4.0)


# Claude answers these the same way however often it is asked. Everything else
# from the SDK (a dropped connection, a timeout, 408, 409, 429, 5xx, 529
# overloaded) can succeed on a later attempt.
_ANTHROPIC_RETRYABLE_STATUSES = frozenset({408, 409, 429})


def _is_permanent(exc: Exception) -> bool:
    """A Claude 4xx that is not about timing: a PDF it cannot read, a request it
    rejects, a bad key. Retried, it fails again after the backoff. On the first
    boot with LLM_PROVIDER=anthropic (2026-11-03) reconciliation sent each
    unreadable PDF stuck in the dev database three times and held the pipeline
    slot for the full 5 s of backoff."""
    return (
        isinstance(exc, AnthropicStatusError)
        and exc.status_code < 500
        and exc.status_code not in _ANTHROPIC_RETRYABLE_STATUSES
    )


async def _with_retry(stage: str, make_call):
    """Run make_call() retrying RETRY_DELAYS times on transient errors.

    Non-transient errors (RuntimeError = misconfiguration, a permanent Claude
    4xx) propagate at once.
    """
    last_exc: Exception | None = None
    for attempt, delay in enumerate((*RETRY_DELAYS, None)):
        try:
            return await make_call()
        except (
            httpx.HTTPError, MistralError, ClientError, EndpointConnectionError, OpenAIAPIError,
            AnthropicAPIError,
        ) as exc:
            if _is_permanent(exc):
                raise
            last_exc = exc
            if delay is None:
                break
            logger.warning(
                "%s failed (attempt %d, retrying in %.0fs): %s",
                stage, attempt + 1, delay, exc,
            )
            await asyncio.sleep(delay)
    raise last_exc


def _cut_summary(locale: str | None) -> str:
    """The summary of a cut visit the summarizer gave nothing for (no key, a refusal,
    retries spent): the coded cut line alone, in her locale, with no model call. Before,
    the summary was None and only the transcript said the recording stopped, so she
    never saw it on the visit (third QA wave 2026-11-13). Same line, same locale fallback
    as summarize_consultation(interrupted=True)."""
    code = (locale or "es")[:2].lower()
    return f"- {CUT_LINE.get(code, CUT_LINE['es'])}"


def _text_after_failure(mime_type: str, raw_text: str) -> str:
    """What survives a pipeline failure: a text document (Telegram diary,
    notes) already IS its text, so a failed extract/embed keeps it; for
    audio/pdf/image an empty raw_text marks the document as failed."""
    return raw_text if mime_type.startswith("text/") else ""


def _file_name_from_key(s3_key: str) -> str:
    """users/{uid}/{uuid4}-{safe_name} → safe_name (the user-facing name)."""
    leaf = s3_key.rsplit("/", 1)[-1]
    # uuid4 canonical form is 36 chars followed by the '-' separator we add
    return leaf[37:] if len(leaf) > 37 and leaf[36] == "-" else leaf


def _doc_to_out(
    doc: Document,
    *,
    entity_count: int = 0,
    chunk_count: int = 0,
    original: bool | None = None,
    audio_until: datetime | None = None,
) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        source=doc.source,
        mime_type=doc.mime_type,
        file_name=_file_name_from_key(doc.s3_key),
        raw_text=doc.raw_text,
        created_at=doc.created_at,
        processed_at=doc.processed_at,
        status=derive_status(doc.raw_text, doc.processed_at),
        entity_count=entity_count,
        chunk_count=chunk_count,
        speaker_names=(doc.document_metadata or {}).get("speaker_names"),
        summary=(doc.document_metadata or {}).get("summary"),
        diary_date=(doc.document_metadata or {}).get("diary_date"),
        extraction=(doc.document_metadata or {}).get("extraction"),
        original=original,
        audio_until=audio_until,
    )


_processing_semaphore: asyncio.Semaphore | None = None


def _get_processing_semaphore() -> asyncio.Semaphore:
    global _processing_semaphore
    if _processing_semaphore is None:
        _processing_semaphore = asyncio.Semaphore(settings.doc_processing_concurrency)
    return _processing_semaphore


# Strong references to in-flight reconciliation tasks. The event loop only
# holds a weak one, so a bare create_task() can be garbage-collected
# mid-pipeline (asyncio docs) — the same trap telegram_diary documents.
_BACKGROUND_TASKS: set[asyncio.Task] = set()


async def _clear_derived_rows(session: AsyncSession, document_id: uuid.UUID) -> None:
    """Drop the entities and chunks a previous attempt left behind.

    Reprocessing without this duplicates every entity and every chunk of a
    document that failed halfway: the second run re-extracts the same
    findings, and the chat then retrieves the same quote three times and
    cites it three times. Entities are HARD-deleted rather than tombstoned
    because they are derived data, not the parent's record: the document and
    its raw_text (which is what she wrote or what was said) are untouched.
    """
    await session.execute(sa.delete(Entity).where(Entity.document_id == document_id))
    await session.execute(sa.delete(Chunk).where(Chunk.document_id == document_id))


def _spawn_pipeline(document_id: uuid.UUID, mime_type: str, is_consulta: bool) -> asyncio.Task:
    task = asyncio.create_task(process_document(document_id, mime_type, is_consulta))
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task


async def cancel_background_pipelines(grace_s: float = 10.0) -> int:
    """Cancel the pipelines boot reconciliation spawned and wait for them to
    unwind. Called by the lifespan BEFORE it disposes the engine.

    Why it exists: `requeue_stuck_documents` (audit 4.4) starts one task per
    stuck document and the lifespan used to forget them. At shutdown it
    cancelled its own sweep and reminder tasks, then disposed the engine,
    while these pipelines were still mid-query. They kept checking connections
    out of the freshly rebuilt pool, and the loop teardown that followed
    killed them before `async with AsyncSessionLocal()` could hand the
    connection back. SQLAlchemy then logged "garbage collector is trying to
    clean up non-checked-in connection". The same ordering applies in
    production whenever a pipeline is in flight at SIGTERM; the test suite
    only made it visible, because every `TestClient(app)` boots and stops a
    lifespan against a dev database full of stuck rows.

    Cancelling is safe by design: `processed_at` is only written in the final
    transaction, so a cancelled document is still "stuck" and the next boot
    requeues it, exactly as it would after a crash. What changes is that the
    cancellation now lands inside a live loop, where each session's own
    `close()` runs to completion and the connection really goes back.

    `grace_s` bounds the wait so a pipeline that swallows cancellation can
    never hold a deploy hostage. Returns how many tasks were cancelled.
    """
    tasks = [task for task in _BACKGROUND_TASKS if not task.done()]
    for task in tasks:
        task.cancel()
    if tasks:
        _done, pending = await asyncio.wait(tasks, timeout=grace_s)
        if pending:
            logger.warning(
                "%d document pipeline(s) ignored cancellation for %.0fs at shutdown",
                len(pending), grace_s,
            )
    return len(tasks)


async def requeue_stuck_documents(limit: int | None = None) -> list[uuid.UUID]:
    """Re-enqueue documents a dead worker left mid-pipeline. Called at boot.

    The audit's finding (4.2 "no hay cola durable"): all heavy work is
    `background.add_task(process_document, ...)` in this process. A deploy, an
    OOM or a power cut in the middle kills the task, and nothing anywhere
    retried it — `grep -i "requeue|reprocess|stuck"` over the API returned
    zero. A mother recorded a 20-minute appointment, got her 201 and
    "procesando", and the screen said "procesando" for ever while the audio
    sat in MinIO with no transcript, no entities and no retry button.

    This is the minimum viable durability until a real queue exists: at every
    boot, anything created more than `document_stuck_after_minutes` ago and
    still unprocessed is cleaned of its half-written derivatives and run
    again. `_process_document_inner` always writes `processed_at` in its final
    transaction, failure included, so a requeued document ends either "ready"
    or "failed" — never "processing" for ever.

    Returns the ids requeued (empty list when there is nothing to do).
    """
    cap = settings.document_requeue_limit if limit is None else limit
    cutoff = datetime.now(timezone.utc) - timedelta(
        minutes=settings.document_stuck_after_minutes
    )
    async with AsyncSessionLocal() as session:
        rows = (
            await session.execute(
                select(Document.id, Document.mime_type, Document.source)
                .where(
                    Document.processed_at.is_(None),
                    Document.deleted_at.is_(None),
                    Document.created_at < cutoff,
                )
                # NEWEST first, not oldest. With a cap, oldest-first
                # starves exactly the rows this exists for: a dev or prod
                # database accumulates permanently unprocessable relics (a
                # blob deleted, a format never supported), and they would eat
                # the whole budget at every boot while the upload a parent is
                # staring at right now is never reached.
                .order_by(Document.created_at.desc())
                .limit(cap)
            )
        ).all()
        for doc_id, _mime, _source in rows:
            await _clear_derived_rows(session, doc_id)
        if rows:
            await session.commit()

    for doc_id, mime, source in rows:
        logger.warning(
            "requeueing document %s stuck since before %s (source=%s)",
            doc_id, cutoff.isoformat(), source,
        )
        _spawn_pipeline(doc_id, mime, source == "consulta")
    return [row[0] for row in rows]


# Its own Task (upload, Telegram, boot reconciliation): OCR, extraction, summary
# and embeddings of this document are counted as ingestion.
@usage.in_surface("ingestion")
async def process_document(document_id: uuid.UUID, mime_type: str, is_consulta: bool = False) -> None:
    # Cap concurrent pipelines: a burst of uploads queues here instead of
    # each grabbing a DB connection + Mistral call at once (pool/API
    # exhaustion → 500). Waiting tasks hold no connection.
    async with _get_processing_semaphore():
        await _process_document_inner(document_id, mime_type, is_consulta)
    if is_consulta:
        from adelia.routers.users import sweep_blob_tombstones
        try:
            await sweep_blob_tombstones()
        except Exception:  # noqa: BLE001 — sweep retries at next boot/upload
            logger.exception("opportunistic tombstone sweep failed")


async def _process_document_inner(document_id: uuid.UUID, mime_type: str, is_consulta: bool = False) -> None:
    """BackgroundTask: download from S3, transcribe/OCR, extract entities,
    chunk + embed.

    DB connections are held only for two short reads/writes — never across
    the slow OCR/extract/embed network I/O. Holding a pooled connection for
    the whole ~6s pipeline exhausted the pool under concurrent uploads
    (QueuePool timeout → 500). Entity/Chunk ids are generated client-side so
    the in-memory records can be built before any second connection.
    """
    # Short read: just the fields the pipeline needs, then release the conn.
    async with AsyncSessionLocal() as session:
        doc = await session.get(Document, document_id)
        if doc is None:
            return
        s3_key = doc.s3_key
        user_id = doc.user_id
        profile_id = doc.profile_id
        preset_text = doc.raw_text or ""
        meta = doc.document_metadata or {}
        notify_telegram = bool(meta.get("telegram_chat_id"))
        # Telegram diary/caption context (see adelia.services.telegram_diary).
        diary_date = meta.get("diary_date") or None
        caption = (meta.get("caption") or "").strip()
        doc_locale = meta.get("locale") or "es"
        # The recorder uploaded a recording that a reload, a closed tab or the browser
        # itself cut short (consulta-recorder.tsx sets the flag; she never stopped it).
        consult_cut = is_consulta and bool(meta.get("interrupted"))
        profile_name: str | None = None
        if diary_date and profile_id is not None:
            profile = await session.get(Profile, profile_id)
            profile_name = profile.display_name if profile is not None else None

    raw_text = ""
    summary: str | None = None
    extraction_report: ExtractionReport | None = None
    entities: list[Entity] = []
    chunks: list[Chunk] = []
    # Whether storage still had the file in this run (the retention write below).
    blob_read = False

    try:
        body_stream = await storage.get_object(s3_key)
        body = await asyncio.to_thread(body_stream.read)
        blob_read = True

        # Stage 1: raw text via transcribe (audio) or OCR (pdf/image)
        if _is_audio(mime_type):
            raw_text = await _with_retry(
                "transcribe", lambda: transcribe_audio(body, mime_type, diarize=is_consulta)
            )
        elif mime_type == "application/pdf" or mime_type.startswith("image/"):
            raw_text = await _with_retry("ocr", lambda: extract_text_from_pdf(body, mime_type))
            if caption and raw_text and raw_text.strip():
                # A photo/PDF caption ("Analítica 12/08, Dra. X") is context
                # worth indexing with the OCR text. Never on its own: a
                # caption must not turn an unreadable photo into "ready".
                raw_text = f"{caption}\n\n{raw_text}".strip()
        elif mime_type.startswith("text/"):
            # Diary/notes arrive already as text (Telegram, in-app): no stage 1.
            # A forwarded .txt/.md has no preset text: read the stored body.
            raw_text = preset_text or body.decode("utf-8", errors="replace").strip()

        if raw_text and diary_date and not is_consulta and _is_audio(mime_type):
            # Voice diary entries get the same "Diario de <name>, <date>."
            # header as text ones, so chunks and entities carry the day.
            from adelia.services.telegram_diary import render_diary_text

            raw_text = render_diary_text(raw_text, diary_date, profile_name, doc_locale)

        # What the entity extractor reads: the whole text, except for a cut visit (below).
        extract_text = raw_text
        if raw_text and is_consulta:
            # Courtesy stage for recordings: a few strict bullets so the mom
            # gets the takeaway without rereading everything. Best-effort:
            # any failure leaves summary=None and the pipeline continues.
            try:
                summary = await _with_retry(
                    "summarize",
                    lambda: summarize_consultation(raw_text, interrupted=True, locale=doc_locale)
                    if consult_cut else summarize_consultation(raw_text),
                ) or None
            except Exception:  # noqa: BLE001 — courtesy, never fatal
                logger.exception("consultation summary failed (continuing)")
                summary = None
            if consult_cut and not summary:
                # A cut visit says so even when the summarizer gave nothing.
                summary = _cut_summary(doc_locale)
            if consult_cut:
                # Entities come only from what was surely said whole: the fragment
                # ("si sube de 30?", cut inside "treinta y ocho") must never be stored
                # as a value the home or the agent could cite (third QA wave 2026-11-13).
                extract_text = drop_cut_sentence(raw_text)
                # The stored transcript says where it stopped, so the transcript view
                # and the chat about this visit never read the fragment as finished
                # (third QA wave 2026-11-13). After the summary, which leaves it out.
                raw_text = mark_cut(raw_text, doc_locale)

        if raw_text:
            # Stage 2: entity extraction (ids assigned now for entity_ranges). A cut
            # visit with only its fragment has nothing whole to extract from.
            extracted: list[ExtractedEntity] = []
            if extract_text.strip():
                extracted = await _with_retry(
                    "extract",
                    lambda: (extract_entities(extract_text, diary_date=diary_date)
                             if diary_date else extract_entities(extract_text)),
                )
            # Plain-list fakes carry no report; the real extractor always does.
            extraction_report = getattr(extracted, "report", None)
            entity_ranges: dict[str, tuple[int, int]] = {}
            for ex in extracted:
                eid = uuid.uuid4()
                entities.append(Entity(
                    id=eid,
                    user_id=user_id,
                    profile_id=profile_id,
                    document_id=document_id,
                    entity_type=ex.entity_type,
                    coding_system=ex.coding_system,
                    code=ex.code,
                    name=ex.name,
                    value=ex.value,
                    event_date=ex.event_date,
                    status=ex.status,
                    provenance=ex.provenance,
                    confidence=ex.confidence,
                    raw_quote=ex.raw_quote,
                    page=ex.page,
                    needs_review=ex.confidence < NEEDS_REVIEW_CONFIDENCE_THRESHOLD,
                ))
                # Only a quote that occurs exactly once has a place. find() used
                # to return the FIRST occurrence of a repeated quote and link the
                # entity to the wrong chunk; an ambiguous quote now gets no range
                # (the entity is still saved, see workers.extract.locate_quote).
                span = locate_quote(raw_text, ex.raw_quote)
                if span is not None:
                    entity_ranges[str(eid)] = span

            # Stage 3: hierarchical chunking
            chunk_output = chunk_hierarchical(
                raw_text,
                ChunkConfig(small_size=350, parent_size=1500, overlap=50),
                entity_ranges=entity_ranges,
            )
            small = chunk_output.small_chunks
            chunk_texts = [sc.content for sc in small]

            # Stage 4: embed (slow network I/O — no DB connection held)
            vectors = await _with_retry("embed", lambda: embed_texts(chunk_texts)) if chunk_texts else []
            for sc, vec in zip(small, vectors, strict=True):
                chunks.append(Chunk(
                    document_id=document_id,
                    user_id=user_id,
                    profile_id=profile_id,
                    content=sc.content,
                    chunk_index=sc.chunk_index,
                    embedding=vec,
                    chunk_metadata={
                        "parent_index": sc.parent_index,
                        "token_count": sc.token_count,
                        "start_char": sc.start_char,
                        "end_char": sc.end_char,
                        "entity_ids": sc.entity_ids,
                    },
                ))
    except (
        RuntimeError, httpx.HTTPError, MistralError, ClientError, EndpointConnectionError,
        OpenAIAPIError, AnthropicAPIError,
    ) as exc:
        logger.exception("process_document failed for document_id=%s: %s", document_id, exc)
        raw_text, entities, chunks = _text_after_failure(mime_type, raw_text), [], []
        extraction_report = None  # nothing was persisted, so there is nothing to explain
    except Exception as exc:  # noqa: BLE001 — final fallback to set processed_at
        logger.exception("process_document unexpected failure for document_id=%s: %s", document_id, exc)
        raw_text, entities, chunks = _text_after_failure(mime_type, raw_text), [], []
        extraction_report = None  # nothing was persisted, so there is nothing to explain

    # Short write: persist everything in one quick transaction.
    async with AsyncSessionLocal() as session:
        doc = await session.get(Document, document_id)
        if doc is None:
            return
        # A text document (diary entry) keeps the text the parent wrote even
        # when extract/embed failed: the entry must never vanish from the DB.
        doc.raw_text = raw_text or (preset_text if mime_type.startswith("text/") else "") or None
        if entities:
            session.add_all(entities)
        if chunks:
            session.add_all(chunks)
        await briefing_repo.mark_stale_for_user(
            session, user_id=user_id, since=datetime.now(timezone.utc)
        )
        doc.processed_at = datetime.now(timezone.utc)
        # Brings an existing tombstone forward and creates none, with one
        # exception below. The ingestion paths that must expire wrote theirs
        # already: the consulta recording at upload, the Telegram voice note in
        # telegram_diary.ingest_bytes. An audio a parent filed through the
        # ordinary upload zone (upload-zone.tsx accepts audio/*, and its
        # FormData sends no `source`, so it lands as "web") has none, and
        # deleting it would be more retention than /privacidad and the DPIA
        # announce, which say the exception is the consultation audio.
        # `not_before is not None` also stops a +48h from resurrecting the
        # NULL that routers/users.py writes when the account is erased.
        existing_tombstone = (
            await session.get(BlobTombstone, s3_key) if _is_audio(mime_type) else None
        )
        on_clock = existing_tombstone is not None and existing_tombstone.not_before is not None
        # The exception: a consultation with no row at all. Recordings made
        # before the tombstone was written at upload (audit 1.9) never got one,
        # and since this write only moved an existing date, reprocessing such a
        # visit left its audio in storage with no end (review of 2026-12-14).
        # Only when the file was read in this run: the sweep drops the row with
        # the blob, and a fresh +7 days on a recording already deleted would
        # make its page say the audio still waits for a retry.
        unscheduled_consultation = (
            doc.source == "consulta" and _is_audio(mime_type)
            and existing_tombstone is None and blob_read
        )
        if on_clock or unscheduled_consultation:
            # Transcription succeeded (raw_text non-empty): bring the deletion
            # forward to 48h, the window the privacy policy promises (there is
            # no playback UI, the access is to the transcript).
            # Transcription failed (raw_text empty): the upload-time 7 days,
            # enough to retry/inspect before the source audio is gone. Never
            # later than the date already there (schedule_audio_deletion).
            grace = AUDIO_GRACE_PROCESSED if raw_text else AUDIO_GRACE_UNPROCESSED
            await schedule_audio_deletion(session, s3_key, grace)
            doc.document_metadata = {
                **(doc.document_metadata or {}),
                "audio_deleted_scheduled": True,
            }
        if extraction_report is not None:
            # What the extractor kept and why it discarded the rest, so a thin
            # record is explained (surfaced as DocumentOut.extraction).
            doc.document_metadata = {
                **(doc.document_metadata or {}),
                "extraction": extraction_report.model_dump(),
            }
        if summary:
            # Written whatever the retention branch decided: the consultation
            # summary is the parent's takeaway from the appointment, not an
            # attribute of the blob's expiry.
            doc.document_metadata = {**(doc.document_metadata or {}), "summary": summary}
        await session.commit()

    if notify_telegram:
        from adelia.services.telegram_diary import notify_processed
        try:
            await notify_processed(document_id)
        except Exception:  # noqa: BLE001 — a failed nudge never fails the pipeline
            logger.exception("telegram notify failed for document_id=%s", document_id)


def recording_start(said: str | None, born: date | None, now: datetime) -> datetime | None:
    """When a visit uploaded late began, or None for "use the upload's time".

    A visit recovered from the phone is uploaded hours or days after it
    happened, and it was filed on the day of the upload: Historial put Monday's
    check-up on Thursday (decided 2026-12-15). The recorder says when it
    started, by the phone's clock. Nobody else does: never the model, which
    would be guessing at a date.

    A phone's clock can be wrong, so it is believed only where it can be true:
    not in the future, and not before the child was born (from 00:00 in Madrid
    of that day). With no birth date on the profile there is nothing to hold it
    against and it is not used. Never a 4xx: the recording cannot be made again
    and its date is not worth losing it for.
    """
    from adelia.agent.graph import LOCAL_TZ

    if not said or born is None:
        return None
    try:
        at = datetime.fromisoformat(said)
    except ValueError:
        return None
    if at.tzinfo is None:  # an hour of nowhere: the recorder always sends UTC
        return None
    if not datetime.combine(born, time.min, tzinfo=LOCAL_TZ) <= at <= now:
        return None
    return at


@router.post(
    "",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[PAID],
)
async def upload_document(
    background: BackgroundTasks,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    file: UploadFile = File(...),
    profile_id: Annotated[uuid.UUID | None, Form()] = None,
    source: Annotated[str, Form()] = "web",
    consent_policy_version: Annotated[str | None, Form()] = None,
    locale: Annotated[str, Form()] = "es",
    interrupted: Annotated[bool, Form()] = False,
    recorded_at: Annotated[str | None, Form()] = None,
):
    content_type = normalize_mime(file.content_type)
    if content_type not in ALLOWED_MIME:
        raise HTTPException(status_code=415, detail=f"Unsupported mime: {file.content_type}")
    if source not in VALID_SOURCES:
        raise HTTPException(status_code=400, detail=f"Invalid source: {source}")
    is_consulta = source == "consulta"
    if is_consulta and not _is_audio(content_type):
        raise HTTPException(status_code=400, detail="Consulta recordings must be audio")
    if is_consulta and not consent_policy_version:
        raise HTTPException(
            status_code=400,
            detail="consent_policy_version required for consulta recordings",
        )
    if is_consulta and consent_policy_version and len(consent_policy_version) > 64:
        # Matches ConsentEvent.policy_version (String(64)) — reject here with a
        # clean 400 instead of letting an oversized value hit the DB and 500.
        raise HTTPException(
            status_code=400,
            detail="consent_policy_version exceeds 64 characters",
        )
    born: date | None = None
    if profile_id is not None:
        # Ownership check BEFORE the S3 put (fail fast, no orphan blob) — a
        # client-supplied profile_id would otherwise let a request plant a
        # Document/ConsentEvent/Entity/Chunk under another user's profile.
        # Same idiom as adelia.routers.enrichment.get_user_profile.
        async with AsyncSessionLocal() as db:
            owned_profile = await profile_service.get_profile(
                db, profile_id=profile_id, user_id=user_id
            )
        if owned_profile is None:
            raise HTTPException(status_code=404, detail="Profile not found")
        born = owned_profile.date_of_birth

    # What passes the form's ceiling (body_limit.capped_route) by its margin. The
    # parser counted the file as it came, so it is refused without being read.
    if (file.size or 0) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=TOO_BIG)
    body = await file.read()
    safe_name = re.sub(r"[^\w.\-]", "_", pathlib.Path(file.filename or "upload").name)
    s3_key = f"users/{user_id}/{uuid.uuid4()}-{safe_name}"
    # Upload to S3 BEFORE acquiring a DB connection — a pooled connection held
    # across the blob upload exhausted the pool under concurrent uploads.
    await storage.put_object(s3_key, io.BytesIO(body), content_type=content_type)

    uploaded = datetime.now(timezone.utc)
    # id generated client-side (not left to the Column default) — the
    # ConsentEvent below needs doc.id before the INSERT flush would assign
    # one; see the _process_document_inner docstring for the same pattern.
    doc = Document(
        id=uuid.uuid4(),
        user_id=user_id,
        source=source,
        mime_type=content_type,
        s3_key=s3_key,
        profile_id=profile_id,
        # A consult recording the recorder recovered after a reload or a closed tab:
        # the summary must say it was cut and not state its last, partial sentence
        # (third QA wave 2026-11-13). In the row, so a boot requeue keeps it.
        document_metadata=(
            {"interrupted": True, "locale": locale[:8]} if is_consulta and interrupted else None
        ),
        # The day a visit is filed under, here and in every list. When it was
        # uploaded stays on its ConsentEvent, and the deletion of the audio
        # counts from the upload (schedule_audio_deletion), never from this.
        created_at=(
            recording_start(recorded_at, born, uploaded) if is_consulta else None
        ) or uploaded,
    )
    async with AsyncSessionLocal() as db:
        db.add(doc)
        try:
            if is_consulta:
                # Same transaction as the Document: the recording's expiry
                # exists from the second it lands, so a crash mid-pipeline
                # cannot leave an appointment recording without a deletion
                # date (audit 1.9). `is_consulta` implies audio, validated
                # above. Deliberately NOT every audio: the upload zone accepts
                # audio/* with source="web", and an audio a parent filed as a
                # document of hers is a document, not a recording on a
                # retention clock.
                await schedule_audio_deletion(db, s3_key, AUDIO_GRACE_UNPROCESSED)
            if is_consulta:
                # Flush the Document INSERT before adding the ConsentEvent: there
                # is no ORM relationship() between them (only a bare FK column),
                # so unit-of-work flush ordering doesn't infer it and Postgres's
                # (non-deferred) FK check can fire on consent_events before
                # documents has the row. Flush and the ConsentEvent add both sit
                # inside this try so a failure here also triggers the orphan-blob
                # compensation below, same as a failed commit.
                await db.flush()
                db.add(ConsentEvent(
                    user_id=user_id,
                    profile_id=profile_id,
                    document_id=doc.id,
                    event_type="recording_informed_professional",
                    policy_version=consent_policy_version,
                    locale=locale[:8],
                ))
            await db.commit()
        except Exception:
            # Compensate: a failed flush/commit after the S3 put would leave an
            # orphan blob nobody references (transactional-outbox carry-over).
            try:
                await storage.delete_object(s3_key)
            except Exception:  # noqa: BLE001 — best effort, original error matters
                logger.exception("orphan blob cleanup failed for %s", s3_key)
            raise
        await db.refresh(doc)

    background.add_task(process_document, doc.id, content_type, is_consulta)

    return _doc_to_out(doc)


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    profile_id: Annotated[uuid.UUID | None, Query()] = None,
):
    """The account's documents, optionally narrowed to one child.

    `profile_id` is opt-in rather than resolved from the default profile: the
    list is also the GDPR-facing view of everything the account holds, and a
    silent default would hide a second child's records from the only screen
    that shows them. The web app sends the active profile explicitly (audit
    4.1, 4.2). Documents filed before profiles existed (profile_id IS NULL)
    stay visible under every profile.
    """
    if profile_id is not None:
        owned = await profile_service.get_profile(
            db, profile_id=profile_id, user_id=user_id
        )
        if owned is None:
            raise HTTPException(status_code=404, detail="Not found")
    # Correlated scalar counts: 2 index lookups per returned row (≤limit),
    # O(page) instead of O(total table) — the previous GROUP BY subqueries
    # seq-scanned entities+chunks across ALL users on every dashboard load.
    entity_count = (
        sa.select(sa.func.count())
        .where(Entity.document_id == Document.id, Entity.deleted_at.is_(None))
        .correlate(Document)
        .scalar_subquery()
    )
    chunk_count = (
        sa.select(sa.func.count())
        .where(Chunk.document_id == Document.id)
        .correlate(Document)
        .scalar_subquery()
    )
    scope = Scope(user_id=user_id, profile_id=profile_id)
    result = await db.execute(
        select(Document, entity_count, chunk_count)
        .where(*scope.where(Document), Document.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        _doc_to_out(doc, entity_count=ec, chunk_count=cc)
        for doc, ec, cc in result.all()
    ]


@router.get("/{doc_id}", response_model=DocumentOut)
async def get_document(
    doc_id: uuid.UUID,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    doc = await db.get(Document, doc_id)
    if doc is None or doc.user_id != user_id or doc.deleted_at is not None:
        raise HTTPException(status_code=404)

    entity_count = await db.scalar(
        sa.select(sa.func.count()).select_from(Entity).where(
            Entity.document_id == doc.id, Entity.deleted_at.is_(None)
        )
    )
    chunk_count = await db.scalar(
        sa.select(sa.func.count()).select_from(Chunk).where(Chunk.document_id == doc.id)
    )

    tombstone = await db.get(BlobTombstone, doc.s3_key)
    return _doc_to_out(
        doc,
        entity_count=entity_count or 0,
        chunk_count=chunk_count or 0,
        original=await _original_is_kept(db, doc),
        audio_until=(
            tombstone.not_before if doc.source == "consulta" and tombstone is not None else None
        ),
    )


# What a browser shows in a tab. Any other type she gets as a download, so a
# file the Telegram bot accepted is never rendered as a page of this origin.
_SHOWN_INLINE = frozenset({"application/pdf", "image/png", "image/jpeg"})


async def _original_is_kept(db: AsyncSession, doc: Document) -> bool:
    """Whether the file she sent is still hers to open (the vault promise,
    docs/specs/ADELIA_SIMPLE.md, 2026-11-24). Until then the blob was written
    at upload and read by the pipeline only: no route gave the PDF, the photo
    of the vaccine card or the voice note back, and the export carries text.

    Never the consultation audio, whatever its state: the DPIA keeps it as a
    means to its transcript (48 h after it, 7 days if it failed), and serving
    it would turn it into an archive. Nor any blob already on a deletion clock
    (a Telegram voice note expires the same way): one rule, read from the
    tombstone the retention code writes, not from a second list of types.

    Nor a row that has no file behind it (review of 2026-12-14). "No tombstone"
    alone said yes to three kinds of row: the demo documents a guest account is
    seeded with (text only, `demo_seed`), the batch row of an Apple Health or
    CCD import (its key is a label outside `users/`, where every writer of a
    blob puts it), and a voice note after its sweep, which drops the tombstone
    with the blob (`audio_deleted_scheduled` is what the pipeline left on the
    row). Every guest saw "Abrir el archivo original" on Lucía's reports and
    got a 404; the same rows filled the backup's `missing` count every night.

    scripts/blob_archive.kept_originals and KEPT_ORIGINALS_SQL in
    scripts/adelia_backup.py are this rule in SQL (tests/test_blob_archive.py
    holds the three together).
    """
    if doc.source == "consulta" or not doc.s3_key.startswith(BLOB_KEY_PREFIX):
        return False
    meta = doc.document_metadata if isinstance(doc.document_metadata, dict) else {}
    if any(meta.get(flag) is True or meta.get(flag) == "true" for flag in NO_FILE_FLAGS):
        return False
    return await db.get(BlobTombstone, doc.s3_key) is None


def _content_disposition(kind: str, name: str) -> str:
    """RFC 6266 with the UTF-8 name of RFC 5987: the upload keeps accented
    letters ("análisis.pdf") and a header must be latin-1, so `filename` is an
    ASCII stand-in for the clients that ignore `filename*`."""
    plain = "".join(c if c.isascii() and c not in '"\\' else "_" for c in name)
    return f"{kind}; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}"


@router.get("/{doc_id}/file")
async def get_document_file(
    doc_id: uuid.UUID,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    """The file she sent, byte for byte. Not behind the paywall: access and
    portability (GDPR art. 15 and 20) are not features one stops paying for.

    Opaque 404 across users, for an erased document, for a recording kept only
    as its transcript and for a blob storage no longer has. The row is read in
    a session closed before the blob is fetched, so no pooled connection waits
    on storage (the pool exhaustion behind the 500s of the upload route).
    """
    async with AsyncSessionLocal() as db:
        doc = await db.get(Document, doc_id)
        if doc is None or doc.user_id != user_id or doc.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Not found")
        if not await _original_is_kept(db, doc):
            raise HTTPException(status_code=404, detail="Not found")
        s3_key, mime_type = doc.s3_key, doc.mime_type

    try:
        stream = await storage.get_object(s3_key)
        content = await asyncio.to_thread(stream.read)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in ("NoSuchKey", "404"):
            raise
        logger.warning("original missing from storage doc_id=%s", doc_id)
        raise HTTPException(status_code=404, detail="Not found") from exc

    kind = "inline" if mime_type in _SHOWN_INLINE else "attachment"
    return Response(
        content=content,
        media_type=mime_type,
        headers={
            "Content-Disposition": _content_disposition(kind, _file_name_from_key(s3_key)),
            # Health records: never in a shared cache, never kept by the browser.
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    doc_id: uuid.UUID,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Erase ONE document and everything derived from it (GDPR art. 17 at
    document granularity — until now the only self-service erasure was the
    whole account).

    The row delete cascades entities and chunks (ON DELETE CASCADE, 0011);
    consent_events.document_id and briefing_citations references go NULL
    (SET NULL) so the consent trail and generated briefings survive. The S3
    blob is tombstoned in the SAME transaction with no grace window (the
    user asked for erasure, not a retry buffer) and swept right after the
    response, in the background.
    Cross-user and nonexistent ids are an opaque 404.
    """
    doc = await db.get(Document, doc_id)
    if doc is None or doc.user_id != user_id:
        raise HTTPException(status_code=404, detail="Not found")

    # not_before is set EXPLICITLY to None: a consulta blob may already carry
    # a 48h-grace tombstone, and merge() only overwrites attributes populated
    # on the source instance. Explicit None collapses any pending grace into
    # immediate erasure — the user asked to delete, not to wait.
    s3_key = doc.s3_key
    await db.merge(BlobTombstone(s3_key=s3_key, not_before=None))
    await db.execute(sa.delete(Document).where(Document.id == doc.id))
    # Briefings may cite the erased entities: flag them for regeneration.
    await briefing_repo.mark_stale_for_user(
        db, user_id=user_id, since=datetime.now(timezone.utc)
    )
    await db.commit()

    # Her blob goes AFTER the 204, and only hers. This request used to await a
    # sweep of every due tombstone in the system, other users' too; with
    # storage slow or unreachable each key costs 4 to 9 s of botocore retries
    # (2026-11-06 night run), so deleting one PDF waited for everybody's
    # backlog. The row is gone at the commit above and the tombstone is
    # durable: the boot and hourly sweeps retry whatever this one misses.
    from adelia.routers.users import _spawn_erasure_sweep

    _spawn_erasure_sweep([s3_key])

    logger.info("document erased user_id=%s doc_id=%s", user_id, doc_id)
    return None


class SpeakerNamesIn(BaseModel):
    """User-assigned names for diarized speakers, keyed by the numeric label
    the transcript already carries ("1" -> "Pediatra"). Small and validated:
    at most 8 speakers, names trimmed to 1-40 chars."""

    speaker_names: dict[str, str]

    @field_validator("speaker_names")
    @classmethod
    def _validate(cls, v: dict[str, str]) -> dict[str, str]:
        if len(v) > 8:
            raise ValueError("too many speakers")
        cleaned: dict[str, str] = {}
        for key, name in v.items():
            if not key.isdigit():
                raise ValueError(f"speaker key must be numeric: {key!r}")
            stripped = name.strip()
            if not (1 <= len(stripped) <= 40):
                raise ValueError("speaker name must be 1-40 chars")
            cleaned[key] = stripped
        return cleaned


@router.patch("/{doc_id}/speakers", response_model=DocumentOut, dependencies=[PAID])
async def set_speaker_names(
    doc_id: uuid.UUID,
    payload: SpeakerNamesIn,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Name the diarized speakers of a transcript (Pediatra / Yo). The names
    live in documents.metadata; a NEW dict is assigned (in-place mutation
    would not mark the JSONB column dirty). Opaque 404 across users."""
    doc = await db.get(Document, doc_id)
    if doc is None or doc.user_id != user_id or doc.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Not found")

    doc.document_metadata = {
        **(doc.document_metadata or {}),
        "speaker_names": payload.speaker_names,
    }
    await db.commit()
    await db.refresh(doc)
    return _doc_to_out(doc)


@router.post(
    "/{doc_id}/reprocess",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[PAID],
)
async def reprocess_document(
    doc_id: uuid.UUID,
    background: BackgroundTasks,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Run the pipeline again on a document that failed or hung (audit 4.4).

    Until now a failed transcription was terminal from the UI: the blob was in
    MinIO, the row said "failed" or "processing" for ever, and the only way to
    try again was to re-record an appointment that cannot be re-recorded.

    `raw_text` is deliberately NOT cleared: for a diary entry it holds what
    the parent typed, and that text is hers, not a derivative. Entities and
    chunks ARE cleared, because they are re-extracted and would otherwise be
    duplicated. Opaque 404 across users, like every other route here.
    """
    doc = await db.get(Document, doc_id)
    if doc is None or doc.user_id != user_id or doc.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Not found")

    await _clear_derived_rows(db, doc.id)
    doc.processed_at = None
    await db.commit()
    await db.refresh(doc)

    background.add_task(process_document, doc.id, doc.mime_type, doc.source == "consulta")
    return _doc_to_out(doc)
