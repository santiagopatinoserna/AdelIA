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


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_the_eldest_is_the_child_born_first_not_the_row_created_first():
    """The row created first is often "Mi perfil", hers and empty, which the first
    visit makes; and the second child can be registered before the first."""
    from datetime import date, datetime, timedelta, timezone

    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service
    from adelia.models import Profile

    user_id = await make_user()
    now = datetime.now(timezone.utc)

    def row(name, relationship, ago, born=None):
        return Profile(user_id=user_id, display_name=name, relationship=relationship,
                       date_of_birth=born, created_at=now - timedelta(days=ago))

    async with AsyncSessionLocal() as session:
        mine = row("Mi perfil", "self", 90, date(1990, 5, 1))
        session.add(mine)
        await session.commit()
        resolve = profile_service.resolve_profile_id
        # No child yet: the only row there is.
        assert await resolve(session, user_id=user_id, profile_id=None) == mine.id
        unborn = row("Sin fecha", "child", 80)
        little = row("Nora", "child", 60, date(2026, 7, 10))
        big = row("Adel", "child", 10, date(2025, 1, 15))
        session.add_all([unborn, little, big])
        await session.commit()
        assert await resolve(session, user_id=user_id, profile_id=None) == big.id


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


# ------------------------------------------- review of 2026-12-15


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_a_corrected_birthday_takes_what_she_measured_at_birth_with_it():
    """The notes of the day she was born stayed on the old day when the agent
    corrected the date: a birth weight dated before the birth, off every curve.
    Her brother's, and what she noted on any other day, do not move."""
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    import sqlalchemy as sa

    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service
    from adelia.models import Observation
    from adelia.services.birth import BirthFields, save_at_birth
    from adelia.services.observations import add_observation

    madrid = ZoneInfo("Europe/Madrid")
    was, born = date(2026, 3, 27), date(2026, 3, 30)  # the clocks change in between
    user_id = await make_user()

    async def rows():
        async with AsyncSessionLocal() as session:
            found = (await session.execute(
                sa.select(Observation).where(Observation.user_id == user_id))).scalars().all()
        return {(r.profile_id, r.kind, r.value): r.observed_at for r in found}

    async with AsyncSessionLocal() as session:
        ids = []
        for name in ("Nora", "Adel"):
            child = await profile_service.create_profile(
                session, user_id=user_id, data=profile_service.ProfileCreate(
                    display_name=name, relationship="child", date_of_birth=was))
            await save_at_birth(session, user_id=user_id, profile_id=child.id, born=was,
                                fields=BirthFields(birth_weight_g=3205, birth_head_cm=34))
            ids.append(child.id)
        nora, adel = ids
        old = datetime(2026, 3, 27, 12, tzinfo=madrid)
        for text, value, at, timed in (
                ("al nacer midió 49 cm", 49.0, old, False),  # written in her own words
                ("mide 50 cm", 50.0, old, False),            # that day, not "at birth"
                ("mide 52 cm", 52.0, datetime(2026, 4, 20, 9, 30, tzinfo=madrid), True)):
            await add_observation(
                session, user_id=user_id, profile_id=nora, kind="length", value=value,
                unit="cm", text=text, observed_at=at, source="chat", timed=timed)
        await session.commit()
    before = await rows()

    # Nothing commits on its own: rolled back, the date and the notes stay together.
    async with AsyncSessionLocal() as session:
        await profile_service.update_profile(
            session, profile_id=nora, user_id=user_id, date_of_birth=born)
        await session.rollback()
    assert await rows() == before

    async with AsyncSessionLocal() as session:
        await profile_service.update_profile(
            session, profile_id=nora, user_id=user_id, date_of_birth=born)
        await session.commit()

    noon = datetime(2026, 3, 30, 12, tzinfo=madrid)
    moved = {(nora, "weight", 3.205), (nora, "head", 34.0), (nora, "length", 49.0)}
    after = await rows()
    assert {k for k, at in after.items() if at != before[k]} == moved
    assert all(after[k] == noon for k in moved)


@pytest.mark.skipif(not PG_AVAILABLE, reason="PG required")
@pytest.mark.asyncio
async def test_no_profile_is_written_with_a_birthday_still_to_come():
    """It turned her age off, and with it the fever rule under 3 months. The check
    sits under the routes, so a new one cannot forget it. Today is her day, not
    UTC's: a baby born after midnight in Madrid is not in the future."""
    from datetime import date, timedelta

    from adelia.db import AsyncSessionLocal
    from adelia.enrichment import profile_service

    user_id = await make_user()
    today = profile_service.local_today()
    async with AsyncSessionLocal() as session:
        child = await profile_service.create_profile(
            session, user_id=user_id, data=profile_service.ProfileCreate(
                display_name="Nora", relationship="child", date_of_birth=today))
        await session.commit()
        with pytest.raises(profile_service.BirthDateInFuture):
            await profile_service.update_profile(
                session, profile_id=child.id, user_id=user_id,
                date_of_birth=today + timedelta(days=1))
        with pytest.raises(profile_service.BirthDateInFuture):
            await profile_service.create_profile(
                session, user_id=user_id, data=profile_service.ProfileCreate(
                    display_name="Leo", relationship="child",
                    date_of_birth=date(today.year + 1, 1, 1)))
        kept = await profile_service.get_profile(session, profile_id=child.id, user_id=user_id)
        assert kept.date_of_birth == today
        assert len(await profile_service.list_profiles(session, user_id=user_id)) == 1


def test_today_is_the_day_in_madrid(monkeypatch):
    """23:30 UTC of the 14th is already the 15th where she lives."""
    from datetime import date, datetime, timezone

    from adelia.enrichment import profile_service

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 14, 23, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(profile_service, "datetime", Clock)
    assert profile_service.local_today() == date(2026, 12, 15)
    # The age too: born that day she is 0 months old, not "of unknown age", which
    # turns off the fever rule under 3 months until UTC catches up.
    assert profile_service.age_in_months(date(2026, 12, 15)) == 0
    assert profile_service.age_in_months(date(2026, 9, 15)) == 3
    profile_service.check_birth_date(date(2026, 12, 15))
    with pytest.raises(profile_service.BirthDateInFuture):
        profile_service.check_birth_date(date(2026, 12, 16))
