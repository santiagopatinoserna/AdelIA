"""0030_birth_and_growth goes up, down and up again (2026-12-14).

Same method as tests/test_migration_observation_timed.py: a throwaway database
on the same server, never the shared dev one. What it adds is a closed list
getting two kinds and one source, and one nullable column with a range, so the
test writes the rows the new constraints must accept and the ones they must
refuse, and checks the way down refuses to lose a length note.
"""
from __future__ import annotations

import uuid

import asyncpg
import pytest

from adelia.config import settings
from adelia.models import (
    GESTATIONAL_WEEKS_MAX, GESTATIONAL_WEEKS_MIN, OBSERVATION_KINDS, OBSERVATION_SOURCES,
    Profile,
)
from tests.pg_gate import PG_AVAILABLE
from tests.test_migration_chat_session_profile import _alembic, _connect
from tests.test_migration_usage_counters import _alembic_words

REVISION = "0030_birth_and_growth"
PREVIOUS = "0029_observation_timed"
#: What this revision allows. The model's lists were read here until 0032 added
#: `milestone` and `daily` to them: those are refused at this revision, and
#: tests/test_migration_milestones.py is where they are let in.
LATER_KINDS, LATER_SOURCES = {"milestone"}, {"daily"}
KINDS = tuple(k for k in OBSERVATION_KINDS if k not in LATER_KINDS)
SOURCES = tuple(s for s in OBSERVATION_SOURCES if s not in LATER_SOURCES)


def test_this_revision_is_on_the_single_chain_and_follows_the_timed_notes():
    """It was the only head until 0031_old_consultation_audio followed it; that
    revision's own test now holds "the only head". What stays true here: one
    head, and this revision in its history, right after the timed notes."""
    heads = _alembic_words("heads")
    chain = _alembic_words("history", "-r", f"{PREVIOUS}:{REVISION}")

    assert len(heads) == 1
    assert REVISION in _alembic_words("history", "-r", f"{REVISION}:{heads[0]}")
    assert [w.rstrip(",") for w in chain[:2]] == [PREVIOUS, REVISION]


async def _note(conn, user_id, kind: str, source: str) -> None:
    await conn.execute(
        "INSERT INTO observations (user_id, kind, text, observed_at, source) "
        "VALUES ($1, $2, 'x', now(), $3)", user_id, kind, source)


async def _profile_columns(database: str) -> set[str]:
    conn = await _connect(database)
    try:
        return {r["column_name"] for r in await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'profiles'")}
    finally:
        await conn.close()


@pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")
@pytest.mark.timeout(480)
async def test_upgrade_downgrade_upgrade_round_trip():
    database = f"adelia_mig_{uuid.uuid4().hex[:10]}"
    admin = await _connect(settings.postgres_db)
    try:
        await admin.execute(f'CREATE DATABASE "{database}"')
    finally:
        await admin.close()
    try:
        _alembic(database, "upgrade", PREVIOUS)
        conn = await _connect(database)
        try:
            user_id = await conn.fetchval(
                "INSERT INTO users (email) VALUES ('mig-birth@adelia.test') RETURNING id")
            # Before: neither the kinds nor the source exist.
            for kind, source in (("length", "agent"), ("head", "agent"), ("weight", "profile")):
                with pytest.raises(asyncpg.CheckViolationError):
                    await _note(conn, user_id, kind, source)
        finally:
            await conn.close()
        assert "gestational_weeks" not in await _profile_columns(database)

        _alembic(database, "upgrade", REVISION)
        assert await _profile_columns(database) == {c.name for c in Profile.__table__.columns}
        conn = await _connect(database)
        try:
            # Every kind and source the model lists, and nothing outside them.
            for kind in KINDS:
                await _note(conn, user_id, kind, "agent")
            for source in SOURCES:
                await _note(conn, user_id, "weight", source)
            for kind, source in (("milestone", "agent"), ("weight", "daily")):
                with pytest.raises(asyncpg.CheckViolationError):
                    await _note(conn, user_id, kind, source)
            with pytest.raises(asyncpg.CheckViolationError):
                await _note(conn, user_id, "height", "agent")
            with pytest.raises(asyncpg.CheckViolationError):
                await _note(conn, user_id, "weight", "form")
            # The weeks: nobody said (NULL), the two edges, and one past each.
            for weeks in (None, GESTATIONAL_WEEKS_MIN, 32, GESTATIONAL_WEEKS_MAX):
                await conn.execute(
                    "INSERT INTO profiles (user_id, display_name, gestational_weeks) "
                    "VALUES ($1, 'x', $2)", user_id, weeks)
            for weeks in (GESTATIONAL_WEEKS_MIN - 1, GESTATIONAL_WEEKS_MAX + 1, 0):
                with pytest.raises(asyncpg.CheckViolationError):
                    await conn.execute(
                        "INSERT INTO profiles (user_id, display_name, gestational_weeks) "
                        "VALUES ($1, 'x', $2)", user_id, weeks)
        finally:
            await conn.close()

        # Down with a length note in the table: it stops, and loses nothing.
        with pytest.raises(AssertionError, match="ck_observations_kind"):
            _alembic(database, "downgrade", "-1")  # asserts alembic's exit code
        conn = await _connect(database)
        try:
            assert await conn.fetchval("SELECT version_num FROM alembic_version") == REVISION
            assert await conn.fetchval(
                "SELECT count(*) FROM observations WHERE kind IN ('length', 'head')") == 2
            assert "gestational_weeks" in await _profile_columns(database)
            # Without what only this revision can hold, it goes down and up again.
            await conn.execute(
                "DELETE FROM observations WHERE kind IN ('length', 'head') OR source = 'profile'")
        finally:
            await conn.close()

        _alembic(database, "downgrade", "-1")
        conn = await _connect(database)
        try:
            assert await conn.fetchval("SELECT version_num FROM alembic_version") == PREVIOUS
            with pytest.raises(asyncpg.CheckViolationError):
                await _note(conn, user_id, "length", "agent")
        finally:
            await conn.close()
        assert "gestational_weeks" not in await _profile_columns(database)

        _alembic(database, "upgrade", REVISION)
        assert await _profile_columns(database) == {c.name for c in Profile.__table__.columns}
    finally:
        admin = await _connect(settings.postgres_db)
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        finally:
            await admin.close()
