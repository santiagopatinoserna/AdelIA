"""Multi-profile service — user owns N profiles (self, child, parent, etc.).

Each profile is an isolated medical vault: documents + entities + chunks +
briefings all scope by profile_id. The user has exactly one `is_default`
profile at a time (DB-enforced via unique partial index).

Legacy data (v0.1) has profile_id=NULL; the auto_resolve_profile helper maps
NULL → user's default profile transparently.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from adelia.models import GESTATIONAL_WEEKS_MAX, GESTATIONAL_WEEKS_MIN, Profile


logger = logging.getLogger(__name__)

Relationship = Literal["self", "child", "parent", "spouse", "sibling", "other"]


@dataclass(frozen=True)
class ProfileCreate:
    display_name: str
    relationship: Relationship
    date_of_birth: date | None = None
    sex: str | None = None
    is_default: bool = False
    #: Completed weeks of pregnancy at birth, when she said (migration 0030).
    gestational_weeks: int | None = None


class BirthDateInFuture(ValueError):
    """A date of birth still to come: a typo, or a pregnancy."""


def local_today() -> date:
    """The day it is for her. `date.today()` is UTC in the container: a baby born
    and registered between midnight and two in the morning was "in the future"."""
    from adelia.agent.graph import LOCAL_TZ

    return datetime.now(LOCAL_TZ).date()


def check_birth_date(born: date | None) -> None:
    """Refuse a date of birth that has not come. Stored, it makes `age_in_months`
    None and quietly turns off every rule that depends on the age, the fever one
    under 3 months first. Checked here, under every route that writes one: the two
    forms had their own check and the agent's `completar_perfil` had none (review
    of 2026-12-15)."""
    if born is not None and born > local_today():
        raise BirthDateInFuture("date_of_birth is in the future")


async def create_profile(
    session: AsyncSession,
    *,
    user_id: UUID,
    data: ProfileCreate,
) -> Profile:
    """Create a new profile for a user.

    If is_default=True, demote the current default first to maintain
    the one-default-per-user invariant. Raises BirthDateInFuture.
    """
    check_birth_date(data.date_of_birth)
    if data.is_default:
        await _clear_default(session, user_id=user_id)

    p = Profile(
        user_id=user_id,
        display_name=data.display_name,
        relationship=data.relationship,
        date_of_birth=data.date_of_birth,
        sex=data.sex,
        is_default=data.is_default,
        gestational_weeks=data.gestational_weeks,
    )
    session.add(p)
    await session.flush()
    return p


async def update_profile(
    session: AsyncSession,
    *,
    profile_id: UUID,
    user_id: UUID,
    display_name: str | None = None,
    date_of_birth: date | None = None,
    sex: str | None = None,
    gestational_weeks: int | None = None,
) -> Profile | None:
    """Update select fields on a profile, scoped to user_id (cross-user isolation).

    Only the provided (non-None) fields are updated. Returns the updated
    profile, or None if not found / not owned by user_id.

    `gestational_weeks` outside what a birth can be (models.GESTATIONAL_WEEKS_*)
    raises ValueError before the database's own CHECK would: the caller turns it
    into a sentence, not into a 500. A date of birth to come raises
    BirthDateInFuture, and one that changes takes her measurements at birth with
    it (services/birth.move_birth_notes), in the caller's transaction.
    """
    check_birth_date(date_of_birth)
    if gestational_weeks is not None and not (
            GESTATIONAL_WEEKS_MIN <= gestational_weeks <= GESTATIONAL_WEEKS_MAX):
        raise ValueError("gestational_weeks out of range")
    target = await get_profile(session, profile_id=profile_id, user_id=user_id)
    if target is None:
        return None

    was = target.date_of_birth
    values: dict = {}
    if display_name is not None:
        values["display_name"] = display_name
    if date_of_birth is not None:
        values["date_of_birth"] = date_of_birth
    if sex is not None:
        values["sex"] = sex
    if gestational_weeks is not None:
        values["gestational_weeks"] = gestational_weeks

    if values:
        stmt = (
            update(Profile)
            .where(Profile.id == profile_id)
            .where(Profile.user_id == user_id)
            .values(**values)
        )
        await session.execute(stmt)
        if date_of_birth is not None and date_of_birth != was:
            from adelia.services.birth import move_birth_notes

            await move_birth_notes(session, user_id=user_id, profile_id=profile_id,
                                   was=was, born=date_of_birth)
        await session.flush()
        target = await get_profile(session, profile_id=profile_id, user_id=user_id)

    return target


async def ensure_default_profile(
    session: AsyncSession,
    *,
    user_id: UUID,
    display_name: str = "Mi perfil",
) -> Profile:
    """Idempotent, also under concurrency: returns the existing default
    profile or creates one.

    Called on user first-login to ensure backward compatibility for v0.1 data.
    A new account's dashboard fires several requests at once, and two of them
    can both see no default and both insert: the second one hit
    idx_profiles_one_default_per_user and answered 500 (2026-11-06 night e2e).
    The insert runs in a savepoint, so losing that race rolls back only the
    insert and returns the row the other request created.
    """
    existing = await _default_profile(session, user_id=user_id)
    if existing is not None:
        return existing

    try:
        async with session.begin_nested():
            return await create_profile(
                session,
                user_id=user_id,
                data=ProfileCreate(
                    display_name=display_name,
                    relationship="self",
                    is_default=True,
                ),
            )
    except IntegrityError:
        winner = await _default_profile(session, user_id=user_id)
        if winner is None:
            raise  # not the one-default race: a real error, keep it loud
        return winner


async def _default_profile(session: AsyncSession, *, user_id: UUID) -> Profile | None:
    stmt = (
        select(Profile)
        .where(Profile.user_id == user_id)
        .where(Profile.is_default.is_(True))
        .where(Profile.deleted_at.is_(None))
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_profiles(session: AsyncSession, *, user_id: UUID) -> list[Profile]:
    stmt = (
        select(Profile)
        .where(Profile.user_id == user_id)
        .where(Profile.deleted_at.is_(None))
        .order_by(Profile.is_default.desc(), Profile.created_at)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_profile(
    session: AsyncSession, *, profile_id: UUID, user_id: UUID
) -> Profile | None:
    """Cross-user isolation — only returns the profile if owned by user_id."""
    stmt = (
        select(Profile)
        .where(Profile.id == profile_id)
        .where(Profile.user_id == user_id)
        .where(Profile.deleted_at.is_(None))
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def set_default_profile(
    session: AsyncSession, *, profile_id: UUID, user_id: UUID
) -> Profile | None:
    """Mark a profile as default + demote the previous default."""
    target = await get_profile(session, profile_id=profile_id, user_id=user_id)
    if target is None:
        return None

    await _clear_default(session, user_id=user_id)

    stmt = (
        update(Profile)
        .where(Profile.id == profile_id)
        .values(is_default=True)
    )
    await session.execute(stmt)
    target = await get_profile(session, profile_id=profile_id, user_id=user_id)
    return target


async def soft_delete_profile(
    session: AsyncSession, *, profile_id: UUID, user_id: UUID
) -> bool:
    """Soft-delete. Cannot delete the only profile a user has.

    Returns False if profile not found OR is the only profile.
    """
    profiles = await list_profiles(session, user_id=user_id)
    if len(profiles) <= 1:
        return False
    target = next((p for p in profiles if p.id == profile_id), None)
    if target is None:
        return False

    from datetime import datetime, UTC

    stmt = (
        update(Profile)
        .where(Profile.id == profile_id)
        .where(Profile.user_id == user_id)
        .values(deleted_at=datetime.now(UTC))
    )
    await session.execute(stmt)

    # If deleted was default, promote the next non-deleted profile to default
    if target.is_default:
        next_default = next((p for p in profiles if p.id != profile_id), None)
        if next_default is not None:
            await session.execute(
                update(Profile)
                .where(Profile.id == next_default.id)
                .values(is_default=True)
            )
    return True


async def _clear_default(session: AsyncSession, *, user_id: UUID) -> None:
    stmt = (
        update(Profile)
        .where(Profile.user_id == user_id)
        .where(Profile.is_default.is_(True))
        .values(is_default=False)
    )
    await session.execute(stmt)


async def resolve_profile_id(
    session: AsyncSession,
    *,
    user_id: UUID,
    profile_id: UUID | None,
) -> UUID | None:
    """Resolve a requested profile_id to a real one (with isolation check).

    If profile_id is None, returns the user's default profile id, and None only
    for an account with no profile at all (a v0.1 legacy user).

    An account that has profiles and no default gets its eldest child, never
    None. None means "the whole account" to every reader (services/scope), so
    for a mother of two created through the API without a default, GET /history,
    GET /today and the agent summed both children under no name, and a note
    was stored with no child and then counted for both, against what each of
    those docstrings promises. The web never leaves an account in that state
    (onboarding, delete and the switcher all keep a default); the API can.
    Review of the #83-#86 stack, 2026-12-14.

    The eldest by date of birth, children before anybody else. It was the
    profile created first, which is often "Mi perfil", the empty row of her own
    that GET /enrichment/profiles makes on the first visit (review of
    2026-12-15). With no child at all it is still the one created first.
    """
    if profile_id is not None:
        p = await get_profile(session, profile_id=profile_id, user_id=user_id)
        return p.id if p else None

    live = (
        select(Profile.id)
        .where(Profile.user_id == user_id)
        .where(Profile.deleted_at.is_(None))
    )
    default = (await session.execute(live.where(Profile.is_default.is_(True)))).scalar_one_or_none()
    if default is not None:
        return default
    is_child = Profile.relationship == "child"
    eldest = await session.execute(live.order_by(
        is_child.desc(), case((is_child, Profile.date_of_birth)).asc().nulls_last(),
        Profile.created_at, Profile.id).limit(1))
    return eldest.scalar_one_or_none()


class ProfileNotFound(LookupError):
    """A child was named and is not a live profile of this account: someone
    else's, or one deleted in another tab. The routes answer an opaque 404."""


async def child_of(*, user_id: UUID, profile_id: UUID | None) -> UUID | None:
    """The child a request is about, before anything is read or written.

    `resolve_profile_id` with its own session and one difference: it says None
    only when the account has no profile at all. A named child who does not
    resolve raises, because None is "the whole account" to every reader
    (services/scope). POST /chat took the unresolved id of a child deleted in
    another tab as None and answered with both siblings' records, and so did
    any database error on the way (review of 2026-12-15). That error is not
    caught here either: with no child known there is nothing safe to read.
    """
    from adelia.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        child = await resolve_profile_id(session, user_id=user_id, profile_id=profile_id)
    if child is None and profile_id is not None:
        raise ProfileNotFound(profile_id)
    return child


# ---------------------------------------------------------------------------
# Who the answer is about (audit 3.3, 3.5, 3.9 and 3.10)
#
# Four separate defects in the audit came from the same hole: nothing read
# the baby's age. The red-flag detector could not apply the "<3 months"
# rule, `evaluar_labs` compared an infant against adult ranges,
# `proximas_vacunas` took the age from whatever the model typed, and every
# briefing header said "0 años". Profile has held `date_of_birth` and `sex`
# all along.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProfileFacts:
    """The three facts every clinical surface needs about the patient."""

    profile_id: UUID | None
    display_name: str | None
    date_of_birth: date | None
    sex: str | None
    #: Whole months lived since birth: the age every clinical rule uses (the
    #: fever rule under 3 months, lab bands, the vaccination calendar). Never
    #: the corrected age of a preterm baby, which is for growth alone.
    age_months: int | None
    #: Completed weeks of pregnancy at birth, None when nobody said. Under 37
    #: her growth is read at her corrected age (agent/pediatrics.growth_age).
    gestational_weeks: int | None = None

    @property
    def has_age(self) -> bool:
        return self.age_months is not None


#: What a surface gets when there is no profile at all (a v0.1 legacy user, a
#: test, a Telegram message before onboarding). Every field is None on
#: purpose: "unknown" must never be renderable as 0.
UNKNOWN_PROFILE = ProfileFacts(None, None, None, None, None)


def age_in_months(date_of_birth: date | None, *, today: date | None = None) -> int | None:
    """Whole months lived, or None when the date of birth is unknown.

    None is the point: `briefing_orchestrator` printed `age=0` for every
    patient because 0 was easier to type than a missing value, and a
    pediatrician reading "0 años" on an 18-month-old stops reading. A future
    date of birth (a typo, or a pregnancy) also returns None rather than a
    negative age.
    """
    if date_of_birth is None:
        return None
    today = today or local_today()
    if date_of_birth > today:
        return None
    months = (today.year - date_of_birth.year) * 12 + (today.month - date_of_birth.month)
    if today.day < date_of_birth.day:
        months -= 1
    return max(months, 0)


async def get_profile_facts(
    session: AsyncSession,
    *,
    user_id: UUID,
    profile_id: UUID | None = None,
) -> ProfileFacts:
    """Resolve the active profile and read the facts off it.

    Never raises for a missing profile: returns UNKNOWN_PROFILE, so a caller
    can always render something honest.
    """
    resolved = await resolve_profile_id(session, user_id=user_id, profile_id=profile_id)
    if resolved is None:
        return UNKNOWN_PROFILE
    profile = await get_profile(session, profile_id=resolved, user_id=user_id)
    if profile is None:
        return UNKNOWN_PROFILE
    return ProfileFacts(
        profile_id=profile.id,
        display_name=profile.display_name,
        date_of_birth=profile.date_of_birth,
        sex=profile.sex,
        age_months=age_in_months(profile.date_of_birth),
        gestational_weeks=profile.gestational_weeks,
    )


async def load_profile_facts(
    *, user_id: UUID, profile_id: UUID | None = None
) -> ProfileFacts:
    """`get_profile_facts` with its own session, best effort.

    Used by the answering surfaces, which run outside a request session and
    must not fail an answer because a profile lookup failed. A DB error here
    degrades the answer (no age-gated rules) and is logged; it never turns
    into a 500 in the middle of a stream. It never widens it either: the facts
    that come back still name the child they were asked for, so a scope built
    from them is hers and not the whole account (review of 2026-12-15).
    """
    from adelia.db import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as session:
            return await get_profile_facts(
                session, user_id=user_id, profile_id=profile_id
            )
    except Exception as exc:  # noqa: BLE001 - degrade, never break the stream
        logger.warning("profile facts unavailable (continuing without age): %s", exc)
        return replace(UNKNOWN_PROFILE, profile_id=profile_id)
