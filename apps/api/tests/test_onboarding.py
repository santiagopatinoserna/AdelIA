"""The three questions a baby-health app has to ask (audit 4.3).

Between the magic link and the first useful pixel there was a credit card and
not one question about the child, so every age-gated clinical rule ran blind:
the "<3 months with a fever" red flag could not fire, the lab ranges compared
an infant against adult values, and the briefing header printed "0 años".
"""
from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from tests.pg_gate import PG_AVAILABLE

pytestmark = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")


async def _as(user_id):
    """An httpx client authenticated as `user_id`. Onboarding is NOT behind
    the paywall, so only the identity dependency is overridden."""
    from adelia.auth import get_current_user_id
    from adelia.main import app

    app.dependency_overrides[get_current_user_id] = lambda: user_id
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _clear_overrides():
    from adelia.main import app

    app.dependency_overrides.clear()


async def test_a_new_account_is_asked_about_the_baby():
    from tests.db_helpers import make_user

    user_id = await make_user()
    try:
        async with await _as(user_id) as ac:
            res = await ac.get("/users/me/onboarding")
    finally:
        _clear_overrides()

    assert res.status_code == 200
    assert res.json()["needed"] is True


async def test_answering_creates_a_child_profile_and_closes_the_screen():
    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service
    from tests.db_helpers import make_user

    user_id = await make_user()
    dob = (date.today() - timedelta(days=200)).isoformat()
    try:
        async with await _as(user_id) as ac:
            created = await ac.post(
                "/users/me/onboarding",
                json={"display_name": "Adel", "date_of_birth": dob, "sex": "M"},
            )
            after = await ac.get("/users/me/onboarding")
    finally:
        _clear_overrides()

    assert created.status_code == 201, created.text
    body = created.json()
    assert body["relationship"] == "child"
    assert body["is_default"] is True
    assert after.json()["needed"] is False

    # And the facts every clinical surface reads are now there.
    async with AsyncSessionLocal() as session:
        facts = await profile_service.get_profile_facts(session, user_id=user_id)
    assert facts.display_name == "Adel"
    assert facts.sex == "M"
    assert facts.age_months == 6


async def test_the_screen_is_skippable_and_stays_skipped():
    """A parent arriving at 3 a.m. with a feverish baby gets past it in one
    tap, and is not asked again on her next device."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    try:
        async with await _as(user_id) as ac:
            skipped = await ac.post("/users/me/onboarding/skip")
            after = await ac.get("/users/me/onboarding")
    finally:
        _clear_overrides()

    assert skipped.status_code == 204
    assert after.json()["needed"] is False


async def test_an_account_that_already_has_a_child_is_never_asked():
    """The agent's completar_perfil tool and the profiles screen both create
    child profiles; re-asking would read as the app not listening."""
    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service
    from tests.db_helpers import make_user

    user_id = await make_user()
    async with AsyncSessionLocal() as session:
        await profile_service.create_profile(
            session,
            user_id=user_id,
            data=profile_service.ProfileCreate(
                display_name="Nora", relationship="child",
                date_of_birth=date(2024, 1, 1), is_default=True,
            ),
        )
        await session.commit()

    try:
        async with await _as(user_id) as ac:
            res = await ac.get("/users/me/onboarding")
    finally:
        _clear_overrides()

    assert res.json()["needed"] is False


async def test_a_future_date_of_birth_is_rejected():
    """Accepting it would make age_in_months return None and silently switch
    off every age-gated clinical rule."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    try:
        async with await _as(user_id) as ac:
            res = await ac.post(
                "/users/me/onboarding",
                json={"display_name": "Adel", "date_of_birth": tomorrow},
            )
    finally:
        _clear_overrides()

    assert res.status_code == 422


async def test_onboarding_needs_authentication():
    from adelia.main import app

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.get("/users/me/onboarding")
    assert res.status_code in (401, 403)


async def test_name_only_is_enough():
    """Date of birth and sex are optional: a name alone still gives the
    briefing header and the profile switcher something true to show."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    try:
        async with await _as(user_id) as ac:
            res = await ac.post(
                "/users/me/onboarding", json={"display_name": "Bebé"}
            )
    finally:
        _clear_overrides()

    assert res.status_code == 201
    assert res.json()["date_of_birth"] is None
    assert res.json()["sex"] is None


async def test_unknown_user_id_does_not_500():
    """The identity comes from a JWT that outlives an erased account."""
    ghost = uuid4()
    try:
        async with await _as(ghost) as ac:
            res = await ac.get("/users/me/onboarding")
    finally:
        _clear_overrides()

    assert res.status_code == 200
    assert res.json()["needed"] is True


async def _profiles_after_onboarding(user_id, *, with_document: bool, with_chat: bool = False):
    """GET /enrichment/profiles first, as the dashboard layout does before it
    sends a new account to onboarding: that read auto-creates the parent's own
    "Mi perfil" row (ensure_default_profile, kept for v0.1 accounts)."""
    import sqlalchemy as sa

    from adelia.auth import require_active_subscription
    from adelia.db import AsyncSessionLocal
    from adelia.main import app
    from adelia.models import ChatSession, Document, Profile

    # /enrichment sits behind the paywall; onboarding does not.
    app.dependency_overrides[require_active_subscription] = lambda: user_id
    try:
        async with await _as(user_id) as ac:
            listed = await ac.get("/enrichment/profiles")
            assert listed.status_code == 200, listed.text
            (own,) = listed.json()
            if with_document:
                async with AsyncSessionLocal() as session:
                    session.add(Document(
                        id=uuid4(), user_id=user_id, profile_id=own["id"], source="manual",
                        mime_type="application/pdf", s3_key=f"t/{uuid4()}.pdf",
                        processed_at=sa.func.now()))
                    await session.commit()
            if with_chat:
                async with AsyncSessionLocal() as session:
                    session.add(ChatSession(user_id=user_id, profile_id=own["id"], title="t"))
                    await session.commit()
            done = await ac.post(
                "/users/me/onboarding",
                json={"display_name": "Nora", "date_of_birth": None, "sex": "F"},
            )
            assert done.status_code == 201, done.text
            after = await ac.get("/enrichment/profiles")
    finally:
        _clear_overrides()
    async with AsyncSessionLocal() as session:
        left = (await session.execute(sa.select(Profile.display_name).where(
            Profile.user_id == user_id, Profile.deleted_at.is_(None)))).scalars().all()
    return [p["display_name"] for p in after.json()], sorted(left)


async def test_onboarding_retires_the_empty_mi_perfil_row():
    """A mother who just named her baby saw two chips, "Nora" and "Mi perfil"
    (in Spanish even in French), the second an empty row nobody asked for
    (RECORRIDO_POC.md). Untouched, it goes; the baby is her only profile."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    listed, left = await _profiles_after_onboarding(user_id, with_document=False)
    assert listed == ["Nora"]
    assert left == ["Nora"]


async def test_onboarding_keeps_an_own_profile_that_holds_documents():
    """The parent's own row is retired only when nothing hangs from it: a v0.1
    account answering the questions late keeps its documents where they are."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    listed, left = await _profiles_after_onboarding(user_id, with_document=True)
    assert sorted(listed) == ["Mi perfil", "Nora"]
    assert left == ["Mi perfil", "Nora"]


async def test_onboarding_keeps_an_own_profile_that_holds_a_chat():
    """Chats carry their child since chat_sessions.profile_id (0024): a
    conversation about the parent's own row is real data, so the row stays."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    listed, left = await _profiles_after_onboarding(user_id, with_document=False, with_chat=True)
    assert sorted(listed) == ["Mi perfil", "Nora"]
    assert left == ["Mi perfil", "Nora"]


# --- from birth (2026-12-14) ---------------------------------------------------
# docs/specs/ADELIA_SIMPLE.md, point 2: the form that registers a child takes,
# optionally, what she measured the day she was born and the weeks she was born
# at. The measurements are notes of that day; the weeks are a fact of hers.


async def _as_subscriber(user_id):
    """Like `_as`, for the routes behind the paywall (/enrichment/profiles):
    `make_user()` is an active subscriber, so the gate would pass on its own;
    it is overridden because it reads the token `_as` never sends."""
    from adelia.auth import require_active_subscription
    from adelia.main import app

    client = await _as(user_id)
    app.dependency_overrides[require_active_subscription] = lambda: user_id
    return client


async def _birth_rows(user_id):
    import sqlalchemy as sa

    from adelia.db import AsyncSessionLocal
    from adelia.models import Observation

    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            sa.select(Observation).where(Observation.user_id == user_id)
            .order_by(Observation.kind)
        )).scalars().all()
    return rows


async def test_what_she_measured_at_birth_is_kept_as_notes_of_that_day():
    from zoneinfo import ZoneInfo

    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service
    from tests.db_helpers import make_user

    user_id = await make_user()
    born = date.today() - timedelta(days=134)
    try:
        async with await _as_subscriber(user_id) as ac:
            created = await ac.post("/users/me/onboarding", json={
                "display_name": "Lucía", "date_of_birth": born.isoformat(), "sex": "F",
                "birth_weight_g": 3205, "birth_length_cm": 49.5, "birth_head_cm": 34,
                "gestational_weeks": 39,
            })
            listed = await ac.get("/enrichment/profiles")
    finally:
        _clear_overrides()

    assert created.status_code == 201, created.text
    profile_id = created.json()["id"]
    assert created.json()["gestational_weeks"] == 39
    assert [p["gestational_weeks"] for p in listed.json() if p["id"] == profile_id] == [39]

    rows = await _birth_rows(user_id)
    # Kilos to the gram, centimetres, in the units every other note uses.
    assert [(r.kind, r.value, r.unit) for r in rows] == [
        ("head", 34.0, "cm"), ("length", 49.5, "cm"), ("weight", 3.205, "kg")]
    madrid = ZoneInfo("Europe/Madrid")
    for row in rows:
        assert str(row.profile_id) == profile_id
        # The day she was born, with no hour nobody gave, said to come from the form.
        at = row.observed_at.astimezone(madrid)
        assert (at.date(), at.hour, at.minute) == (born, 12, 0)
        assert row.timed is False and row.source == "profile"

    async with AsyncSessionLocal() as session:
        facts = await profile_service.get_profile_facts(session, user_id=user_id)
    assert facts.gestational_weeks == 39


async def test_the_birth_part_of_the_form_is_optional_in_every_piece():
    from tests.db_helpers import make_user

    user_id = await make_user()
    born = (date.today() - timedelta(days=30)).isoformat()
    try:
        async with await _as(user_id) as ac:
            created = await ac.post("/users/me/onboarding", json={
                "display_name": "Nora", "date_of_birth": born, "birth_weight_g": 2980})
    finally:
        _clear_overrides()

    assert created.status_code == 201, created.text
    assert created.json()["gestational_weeks"] is None
    assert [(r.kind, r.value) for r in await _birth_rows(user_id)] == [("weight", 2.98)]


async def test_the_weeks_alone_need_no_date_of_birth():
    from tests.db_helpers import make_user

    user_id = await make_user()
    try:
        async with await _as(user_id) as ac:
            created = await ac.post("/users/me/onboarding", json={
                "display_name": "Nora", "gestational_weeks": 32})
    finally:
        _clear_overrides()

    assert created.status_code == 201, created.text
    assert created.json()["gestational_weeks"] == 32
    assert await _birth_rows(user_id) == []


async def test_a_measurement_at_birth_without_the_day_of_birth_is_refused_whole():
    """It would have to be dropped or dated today, and both are a lie on a growth
    curve. Nothing is written: not the profile, not the flag."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    try:
        async with await _as(user_id) as ac:
            refused = await ac.post("/users/me/onboarding", json={
                "display_name": "Nora", "birth_weight_g": 3200})
            after = await ac.get("/users/me/onboarding")
    finally:
        _clear_overrides()

    assert refused.status_code == 422
    assert "date_of_birth" in refused.json()["detail"]
    assert after.json()["needed"] is True
    assert await _birth_rows(user_id) == []


@pytest.mark.parametrize("field, value", [
    ("birth_weight_g", 3),          # kilos typed where grams go
    ("birth_weight_g", 32000),
    ("birth_length_cm", 500),       # millimetres
    ("birth_length_cm", 5),
    ("birth_head_cm", 340),
    ("gestational_weeks", 21),
    ("gestational_weeks", 45),
    ("gestational_weeks", 9),       # months
])
async def test_a_number_no_newborn_has_is_a_422_not_a_point_on_her_curve(field, value):
    from tests.db_helpers import make_user

    user_id = await make_user()
    born = (date.today() - timedelta(days=30)).isoformat()
    try:
        async with await _as(user_id) as ac:
            refused = await ac.post("/users/me/onboarding", json={
                "display_name": "Nora", "date_of_birth": born, field: value})
            after = await ac.get("/users/me/onboarding")
    finally:
        _clear_overrides()

    assert refused.status_code == 422
    assert after.json()["needed"] is True
    assert await _birth_rows(user_id) == []


async def test_a_second_child_is_registered_with_her_birth_too():
    """POST /enrichment/profiles is where a sibling is added: the same optional
    part, the same refusal, and her notes are hers, not her brother's."""
    from tests.db_helpers import make_user

    user_id = await make_user()
    born = date.today() - timedelta(days=10)
    try:
        async with await _as_subscriber(user_id) as ac:
            first = await ac.post("/users/me/onboarding", json={
                "display_name": "Adel", "date_of_birth": "2024-01-10", "birth_weight_g": 3600})
            second = await ac.post("/enrichment/profiles", json={
                "display_name": "Nora", "relationship": "child",
                "date_of_birth": born.isoformat(), "birth_weight_g": 1450,
                "birth_length_cm": 40, "gestational_weeks": 31})
            no_day = await ac.post("/enrichment/profiles", json={
                "display_name": "Leo", "relationship": "child", "birth_head_cm": 34})
            future = await ac.post("/enrichment/profiles", json={
                "display_name": "Leo", "relationship": "child",
                "date_of_birth": (date.today() + timedelta(days=3)).isoformat()})
    finally:
        _clear_overrides()

    assert first.status_code == 201 and second.status_code == 201, second.text
    assert second.json()["gestational_weeks"] == 31
    assert no_day.status_code == 422 and future.status_code == 422
    rows = await _birth_rows(user_id)
    mine = {(str(r.profile_id), r.kind, r.value) for r in rows}
    assert mine == {
        (first.json()["id"], "weight", 3.6),
        (second.json()["id"], "weight", 1.45),
        (second.json()["id"], "length", 40.0),
    }
