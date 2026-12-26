"""Consulta upload: form fields (source/profile_id/consent_policy_version/
locale), atomic ConsentEvent, diarize + profile_id propagation.

Two auth strategies, matching repo convention:
- 400-path tests never reach the DB/S3 (validation happens before either),
  so auth is bypassed via app.dependency_overrides (see test_enrichment_router.py,
  test_sharing.py, test_ingestion_router.py).
- The atomic-ConsentEvent test needs the real upload path (S3 put + DB commit)
  to run, so it uses a real seeded user + JWT, same as test_documents.py, and
  is PG-gated like tests/test_consent_models.py.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from adelia.agent.graph import LOCAL_TZ
from adelia.db import AsyncSessionLocal
from adelia.models import BlobTombstone, ConsentEvent, Document, Profile, User
from adelia.main import app
from adelia.routers.documents import MAX_UPLOAD_BYTES, recording_start

from tests.pg_gate import PG_AVAILABLE
from tests.test_auth import make_token


def _override_auth():
    from adelia.auth import get_current_user_id, require_active_subscription

    user_id = uuid.uuid4()

    async def fake_user_id():
        return user_id

    app.dependency_overrides[get_current_user_id] = fake_user_id
    # /documents is behind the paywall; this fake user has no DB row.
    app.dependency_overrides[require_active_subscription] = fake_user_id
    return user_id


def _clear_overrides():
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers():
    """Bypasses DB-backed auth for tests that never reach the DB/S3 (pure
    validation-error paths)."""
    _override_auth()
    try:
        yield {"Authorization": "Bearer dummy"}
    finally:
        _clear_overrides()


async def _seed_user(email: str) -> uuid.UUID:
    async with AsyncSessionLocal() as session:
        user = User(email=email, subscription_status="active")
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user.id


async def test_upload_consulta_requires_consent(client, auth_headers):
    resp = await client.post(
        "/documents",
        headers=auth_headers,
        files={"file": ("c.webm", b"audio", "audio/webm;codecs=opus")},
        data={"source": "consulta"},
    )
    assert resp.status_code == 400
    assert "consent" in resp.json()["detail"].lower()


async def test_upload_rejects_unknown_source(client, auth_headers):
    resp = await client.post(
        "/documents",
        headers=auth_headers,
        files={"file": ("c.webm", b"audio", "audio/webm")},
        data={"source": "hacker"},
    )
    assert resp.status_code == 400


async def test_upload_consulta_rejects_oversized_policy_version(client, auth_headers):
    """ConsentEvent.policy_version is String(64) — an oversized value must be
    rejected here with a clean 400 instead of hitting the DB and 500ing."""
    resp = await client.post(
        "/documents",
        headers=auth_headers,
        files={"file": ("c.webm", b"audio", "audio/webm;codecs=opus")},
        data={"source": "consulta", "consent_policy_version": "x" * 65},
    )
    assert resp.status_code == 400
    assert "64" in resp.json()["detail"]


async def test_upload_consulta_rejects_non_audio(client, auth_headers):
    resp = await client.post(
        "/documents",
        headers=auth_headers,
        files={"file": ("c.pdf", b"%PDF-1.4", "application/pdf")},
        data={"source": "consulta", "consent_policy_version": "2026-08-17"},
    )
    assert resp.status_code == 400
    assert "audio" in resp.json()["detail"].lower()


async def test_upload_rejects_profile_not_owned_by_user(client, auth_headers, monkeypatch):
    """IDOR guard: a client-supplied profile_id must be verified against
    user_id before it's ever written to Document/ConsentEvent/Entity/Chunk.
    profile_service.get_profile returns None for both "doesn't exist" and
    "belongs to someone else" (same query, see profile_service.get_profile's
    docstring) — mocking that single return value covers both cases, matching
    adelia.routers.enrichment.get_user_profile's 404 behavior.

    No real Postgres needed: get_profile is mocked to never touch the `db`
    argument it's given, so the AsyncSessionLocal() opened around it never
    issues a query and never actually connects.
    """
    from adelia.routers import documents as documents_router

    async def fake_get_profile(db, *, profile_id, user_id):
        return None

    monkeypatch.setattr(documents_router.profile_service, "get_profile", fake_get_profile)

    resp = await client.post(
        "/documents",
        headers=auth_headers,
        files={"file": ("c.pdf", b"%PDF-1.4", "application/pdf")},
        data={"profile_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Profile not found"


@pytest.mark.skipif(
    not PG_AVAILABLE,
    reason="needs Postgres running (docker compose up -d), same as test_profile_service.py",
)
async def test_upload_rejects_cross_user_profile_id(client, monkeypatch):
    """Real end-to-end IDOR check: user A uploads with user B's profile_id.
    Must 404 and must NOT create a Document (nor, transitively, orphan a blob
    — the ownership check runs before the S3 put)."""
    from datetime import date

    from adelia.config import settings
    from adelia.enrichment import profile_service
    from adelia.enrichment.profile_service import ProfileCreate
    from adelia.models import Document

    monkeypatch.setattr(settings, "auth_secret", "test-secret")

    user_a = await _seed_user(f"a-{uuid.uuid4()}@adelia.app")
    user_b = await _seed_user(f"b-{uuid.uuid4()}@adelia.app")
    async with AsyncSessionLocal() as session:
        profile_b = await profile_service.create_profile(
            session,
            user_id=user_b,
            data=ProfileCreate(
                display_name="Hijo de B",
                relationship="child",
                date_of_birth=date(2020, 1, 1),
                sex="F",
            ),
        )
        await session.commit()
        profile_b_id = profile_b.id

    token_a = make_token(str(user_a))

    resp = await client.post(
        "/documents",
        headers={"Authorization": f"Bearer {token_a}"},
        files={"file": ("c.pdf", b"%PDF-1.4", "application/pdf")},
        data={"profile_id": str(profile_b_id)},
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Profile not found"

    async with AsyncSessionLocal() as session:
        docs = (
            await session.execute(
                sa.select(Document).where(Document.user_id == user_a)
            )
        ).scalars().all()
    assert docs == []


@pytest.mark.skipif(
    not PG_AVAILABLE,
    reason="needs Postgres + MinIO running (docker compose up -d), same as test_documents.py",
)
async def test_upload_consulta_creates_consent_event_atomically(client, monkeypatch):
    from adelia.config import settings
    monkeypatch.setattr(settings, "auth_secret", "test-secret")

    user_id = await _seed_user(f"consulta-{uuid.uuid4()}@adelia.app")
    token = make_token(str(user_id))

    resp = await client.post(
        "/documents",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("c.webm", b"audio", "audio/webm;codecs=opus")},
        data={
            "source": "consulta",
            "consent_policy_version": "2026-08-17",
            "locale": "es",
        },
    )
    assert resp.status_code == 201
    doc_id = resp.json()["id"]

    async with AsyncSessionLocal() as session:
        events = (
            await session.execute(
                sa.select(ConsentEvent).where(
                    ConsentEvent.document_id == uuid.UUID(doc_id)
                )
            )
        ).scalars().all()
    assert len(events) == 1
    assert events[0].event_type == "recording_informed_professional"
    assert events[0].policy_version == "2026-08-17"


# --- a visit recovered from the phone is filed when it happened (2026-12-15) ---

_BORN = date(2026, 5, 10)
_NOW = datetime(2026, 12, 15, 18, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("said, kept", [
    # What the recorder sends: Date.toISOString(), UTC with a Z.
    ("2026-12-13T09:15:00.000Z", datetime(2026, 12, 13, 9, 15, tzinfo=timezone.utc)),
    ("2026-12-13T10:15:00+01:00", datetime(2026, 12, 13, 9, 15, tzinfo=timezone.utc)),
    ("2026-12-15T18:00:00Z", _NOW),
    # A phone whose clock runs ahead, by a second or by a year.
    ("2026-12-15T18:00:01Z", None),
    ("2027-12-13T09:15:00Z", None),
    # The day she was born counts from its first minute in Madrid (UTC+2).
    ("2026-05-09T22:00:00Z", datetime(2026, 5, 9, 22, 0, tzinfo=timezone.utc)),
    ("2026-05-09T21:59:59Z", None),
    ("1970-01-01T00:00:00Z", None),
    ("0001-01-01T00:00:00+23:59", None),
    # Not a moment: no zone, no hour, no date, nothing.
    ("2026-12-13T09:15:00", None),
    ("2026-12-13", None),
    ("el lunes", None),
    ("", None),
    (None, None),
])
def test_the_phone_s_clock_is_believed_only_where_it_can_be_true(said, kept):
    assert recording_start(said, _BORN, _NOW) == kept


def test_with_no_birth_date_there_is_nothing_to_hold_the_clock_against():
    assert recording_start("2026-12-13T09:15:00Z", None, _NOW) is None


@pytest.mark.skipif(
    not PG_AVAILABLE,
    reason="needs Postgres + MinIO running (docker compose up -d), same as test_documents.py",
)
async def test_a_recovered_visit_is_filed_on_the_day_it_was_recorded(client, monkeypatch):
    """Recorded on Monday, uploaded on Thursday: Historial, the list and its own
    page say Monday, and the audio still goes 7 days after the upload."""
    from adelia.config import settings
    from adelia.routers import documents

    monkeypatch.setattr(settings, "auth_secret", "test-secret")

    async def _no_pipeline(*_args):
        """What is under test is the row the upload writes, not what follows."""

    monkeypatch.setattr(documents, "process_document", _no_pipeline)
    user_id = await _seed_user(f"consulta-hora-{uuid.uuid4()}@adelia.app")
    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as session:
        child = Profile(user_id=user_id, display_name="Leo", relationship="child",
                        date_of_birth=now.date() - timedelta(days=200), is_default=True)
        session.add(child)
        await session.commit()
        child_id = child.id
    headers = {"Authorization": f"Bearer {make_token(str(user_id))}"}

    async def upload(said: datetime | None, source: str = "consulta") -> dict:
        data = {"source": source, "consent_policy_version": "2026-08-17", "locale": "es",
                "profile_id": str(child_id)}
        if said is not None:
            data["recorded_at"] = said.isoformat()
        resp = await client.post(
            "/documents", headers=headers, data=data,
            files={"file": ("c.webm", b"audio", "audio/webm;codecs=opus")})
        assert resp.status_code == 201, resp.text
        return resp.json()

    recorded = (now - timedelta(days=3)).replace(microsecond=0)
    visit = await upload(recorded)
    assert datetime.fromisoformat(visit["created_at"]) == recorded

    day = recorded.astimezone(LOCAL_TZ).date().isoformat()
    shown = (await client.get(
        "/history", headers=headers,
        params={"profile_id": str(child_id), "month": day[:7]})).json()
    filed = {d["day"]: [doc["id"] for doc in d["documents"]] for d in shown["days"]}
    assert visit["id"] in filed[day]

    # The clocks that cannot be true, the recording that says nothing, and a
    # document that is not a visit: the moment of the upload.
    for said, source in ((now + timedelta(hours=2), "consulta"),
                         (now - timedelta(days=400), "consulta"),
                         (None, "consulta"), (recorded, "web")):
        out = await upload(said, source)
        at = datetime.fromisoformat(out["created_at"])
        assert now <= at <= datetime.now(timezone.utc), (said, source)

    async with AsyncSessionLocal() as session:
        doc = await session.get(Document, uuid.UUID(visit["id"]))
        due = await session.scalar(
            sa.select(BlobTombstone.not_before).where(BlobTombstone.s3_key == doc.s3_key))
        consent = await session.scalar(
            sa.select(ConsentEvent.created_at).where(ConsentEvent.document_id == doc.id))
        # Left processed: an unprocessed row is a real pipeline on the next boot.
        await session.execute(sa.update(Document).where(Document.user_id == user_id)
                              .values(processed_at=now))
        await session.commit()
    assert now + timedelta(days=7) <= due <= datetime.now(timezone.utc) + timedelta(days=7)
    assert consent >= now - timedelta(seconds=5)  # when it was uploaded is kept there


async def test_a_file_one_byte_over_the_ceiling_is_refused_without_reading_it(
    client, auth_headers, monkeypatch
):
    """Inside the margin the form is allowed (adelia/body_limit.py) and over the
    file's own: the parser already knows its size, so it never reaches memory."""
    from starlette.datastructures import UploadFile

    async def read(self, size=-1):
        raise AssertionError("the file was read before its size was looked at")

    monkeypatch.setattr(UploadFile, "read", read)
    resp = await client.post(
        "/documents",
        headers=auth_headers,
        files={"file": ("a.pdf", b"\0" * (MAX_UPLOAD_BYTES + 1), "application/pdf")},
    )
    assert resp.status_code == 413
    assert resp.json()["detail"] == "File exceeds 50 MB limit"
