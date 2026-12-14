"""profile_service tests. PG-gated until env-var migration in v0.2.1."""
from __future__ import annotations


import pytest

from adelia.enrichment.profile_service import ProfileCreate

from tests.db_helpers import make_user
from tests.pg_gate import PG_AVAILABLE


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required — run locally with docker compose up")
@pytest.mark.asyncio
async def test_ensure_default_profile_idempotent():
    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service

    user_id = await make_user()
    async with AsyncSessionLocal() as session:
        a = await profile_service.ensure_default_profile(session, user_id=user_id)
        await session.commit()
        b = await profile_service.ensure_default_profile(session, user_id=user_id)
        await session.commit()
        assert a.id == b.id
        assert a.is_default is True


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_create_additional_profile():
    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service

    user_id = await make_user()
    from datetime import date
    async with AsyncSessionLocal() as session:
        await profile_service.ensure_default_profile(session, user_id=user_id)
        child = await profile_service.create_profile(
            session,
            user_id=user_id,
            data=ProfileCreate(
                display_name="Diego (hijo)",
                relationship="child",
                date_of_birth=date(2018, 6, 15),
                sex="M",
            ),
        )
        await session.commit()
        assert child.relationship == "child"
        assert child.is_default is False


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_set_default_demotes_previous():
    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service

    user_id = await make_user()
    async with AsyncSessionLocal() as session:
        first = await profile_service.ensure_default_profile(session, user_id=user_id)
        second = await profile_service.create_profile(
            session,
            user_id=user_id,
            data=ProfileCreate(display_name="Other", relationship="other"),
        )
        await session.commit()

        # Promote second to default
        promoted = await profile_service.set_default_profile(
            session, profile_id=second.id, user_id=user_id
        )
        await session.commit()

        assert promoted is not None
        assert promoted.is_default is True

        # First should no longer be default
        first_refreshed = await profile_service.get_profile(
            session, profile_id=first.id, user_id=user_id
        )
        assert first_refreshed.is_default is False


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_cannot_delete_only_profile():
    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service

    user_id = await make_user()
    async with AsyncSessionLocal() as session:
        only_one = await profile_service.ensure_default_profile(session, user_id=user_id)
        await session.commit()
        ok = await profile_service.soft_delete_profile(
            session, profile_id=only_one.id, user_id=user_id
        )
        assert ok is False  # protected


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_cross_user_isolation():
    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service

    user_a = await make_user()
    user_b = await make_user()
    async with AsyncSessionLocal() as session:
        a_profile = await profile_service.ensure_default_profile(session, user_id=user_a)
        await session.commit()
        # User B tries to access user A's profile
        result = await profile_service.get_profile(
            session, profile_id=a_profile.id, user_id=user_b
        )
        assert result is None  # opaque 404


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_update_profile():
    from datetime import date

    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service

    user_id = await make_user()
    async with AsyncSessionLocal() as session:
        profile = await profile_service.ensure_default_profile(session, user_id=user_id)
        await session.commit()

        updated = await profile_service.update_profile(
            session,
            profile_id=profile.id,
            user_id=user_id,
            date_of_birth=date(2020, 1, 1),
            sex="F",
        )
        await session.commit()

        assert updated is not None
        assert updated.date_of_birth == date(2020, 1, 1)
        assert updated.sex == "F"
        # display_name untouched since not passed
        assert updated.display_name == profile.display_name

        # Cross-user isolation: other user cannot update
        other_user = await make_user()
        blocked = await profile_service.update_profile(
            session,
            profile_id=profile.id,
            user_id=other_user,
            display_name="Should not apply",
        )
        await session.commit()
        assert blocked is None


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_resolve_profile_id_falls_back_to_default():
    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service

    user_id = await make_user()
    async with AsyncSessionLocal() as session:
        default = await profile_service.ensure_default_profile(session, user_id=user_id)
        await session.commit()
        resolved = await profile_service.resolve_profile_id(
            session, user_id=user_id, profile_id=None
        )
        assert resolved == default.id


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_children_and_no_default_resolve_to_the_oldest_never_to_the_whole_account():
    """None is "the whole account" to every reader. Two children created with no
    default (the API allows it, the web never does) used to resolve to None, and
    Historial, the Hoy card and the agent then read both children as one."""
    from datetime import datetime, timedelta, timezone

    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service
    from adelia.models import Profile

    user_id, nobody = await make_user(), await make_user()
    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as session:
        nora = Profile(user_id=user_id, display_name="Nora", relationship="child",
                       created_at=now - timedelta(days=30))
        adel = Profile(user_id=user_id, display_name="Adel", relationship="child",
                       created_at=now - timedelta(days=2))
        gone = Profile(user_id=user_id, display_name="Antes", relationship="child",
                       created_at=now - timedelta(days=90), deleted_at=now)
        session.add_all([nora, adel, gone])
        await session.commit()
        resolve = profile_service.resolve_profile_id
        assert await resolve(session, user_id=user_id, profile_id=None) == nora.id
        facts = await profile_service.get_profile_facts(session, user_id=user_id)
        assert (facts.profile_id, facts.display_name) == (nora.id, "Nora")
        # A default still wins, and an account with no profile is still None.
        await profile_service.set_default_profile(session, profile_id=adel.id, user_id=user_id)
        await session.commit()
        assert await resolve(session, user_id=user_id, profile_id=None) == adel.id
        assert await resolve(session, user_id=nobody, profile_id=None) is None


def test_profile_create_dataclass():
    """ProfileCreate is the input shape — verify it accepts expected fields."""
    p = ProfileCreate(display_name="Test", relationship="child", sex="F")
    assert p.display_name == "Test"
    assert p.relationship == "child"
    assert p.is_default is False


def test_profile_create_default_flag():
    p = ProfileCreate(display_name="Me", relationship="self", is_default=True)
    assert p.is_default is True


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_ensure_default_profile_survives_two_concurrent_first_loads(monkeypatch):
    """Two first requests at once must share one default profile, not 500.

    The dashboard fires several requests on a new account's first load. Each
    GET /enrichment/profiles ran select-then-insert: both saw no default, both
    inserted, and the second hit idx_profiles_one_default_per_user as an
    IntegrityError (a 500, seen once in the 2026-11-06 night e2e). The barrier
    holds both calls after their select so the race happens every run instead
    of once in a while.
    """
    import asyncio

    import sqlalchemy as sa

    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service
    from adelia.models import Profile

    both_looked = asyncio.Barrier(2)
    real_create = profile_service.create_profile

    async def create_after_both_looked(*args, **kwargs):
        try:
            await asyncio.wait_for(both_looked.wait(), timeout=5)
        except (TimeoutError, asyncio.BrokenBarrierError):
            pass  # only one call got here: nothing to line up
        return await real_create(*args, **kwargs)

    monkeypatch.setattr(profile_service, "create_profile", create_after_both_looked)
    user_id = await make_user()

    async def first_load():
        async with AsyncSessionLocal() as session:
            profile = await profile_service.ensure_default_profile(session, user_id=user_id)
            await session.commit()
            return profile.id

    a, b = await asyncio.wait_for(asyncio.gather(first_load(), first_load()), timeout=30)

    assert a == b
    async with AsyncSessionLocal() as session:
        defaults = await session.scalar(
            sa.select(sa.func.count()).select_from(Profile).where(
                Profile.user_id == user_id,
                Profile.is_default.is_(True),
                Profile.deleted_at.is_(None),
            )
        )
    assert defaults == 1
