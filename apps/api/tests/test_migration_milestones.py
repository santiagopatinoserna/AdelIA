"""0032_milestones goes up, down and up again (2026-12-21).

Same method as tests/test_migration_birth_and_growth.py: a throwaway database on
the same server, never the shared dev one. What it adds is one kind and one
source to a closed list, a nullable column and a partial unique index, so the
test writes the rows the new constraints must accept and the ones they must
refuse, and checks the way down refuses to lose a milestone she ticked.
"""
from __future__ import annotations

import uuid

import asyncpg
import pytest

from adelia.config import settings
from adelia.models import OBSERVATION_KINDS, OBSERVATION_SOURCES, Observation
from tests.pg_gate import PG_AVAILABLE
from tests.test_migration_chat_session_profile import _alembic, _connect
from tests.test_migration_usage_counters import _alembic_words

REVISION = "0032_milestones"
PREVIOUS = "0031_old_consultation_audio"


def test_this_revision_is_the_only_head_and_follows_the_old_recordings():
    heads = _alembic_words("heads")
    chain = _alembic_words("history", "-r", f"{PREVIOUS}:{REVISION}")

    assert heads == [REVISION]
    assert [w.rstrip(",") for w in chain[:2]] == [PREVIOUS, REVISION]


async def _note(conn, user_id, kind: str, source: str, *, profile_id=None, code=None) -> None:
    if code is None:
        await conn.execute(
            "INSERT INTO observations (user_id, kind, text, observed_at, source) "
            "VALUES ($1, $2, 'x', now(), $3)", user_id, kind, source)
    else:
        await conn.execute(
            "INSERT INTO observations (user_id, profile_id, kind, text, observed_at, source, code) "
            "VALUES ($1, $2, $3, 'x', now(), $4, $5)", user_id, profile_id, kind, source, code)


async def _observation_columns(database: str) -> set[str]:
    conn = await _connect(database)
    try:
        return {r["column_name"] for r in await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'observations'")}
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
                "INSERT INTO users (email) VALUES ('mig-milestones@adelia.test') RETURNING id")
            # Before: neither the kind nor the source exists.
            for kind, source in (("milestone", "agent"), ("note", "daily")):
                with pytest.raises(asyncpg.CheckViolationError):
                    await _note(conn, user_id, kind, source)
        finally:
            await conn.close()
        assert "code" not in await _observation_columns(database)

        _alembic(database, "upgrade", REVISION)
        assert await _observation_columns(database) == {
            c.name for c in Observation.__table__.columns}
        conn = await _connect(database)
        try:
            # Every kind and source the model lists, and nothing outside them.
            for kind in OBSERVATION_KINDS:
                await _note(conn, user_id, kind, "agent")
            for source in OBSERVATION_SOURCES:
                await _note(conn, user_id, "weight", source)
            with pytest.raises(asyncpg.CheckViolationError):
                await _note(conn, user_id, "skill", "agent")
            with pytest.raises(asyncpg.CheckViolationError):
                await _note(conn, user_id, "milestone", "page")
            # One tick per child and line; her brother has his own; and notes
            # with no code are as many as she writes.
            nora, adel = [await conn.fetchval(
                "INSERT INTO profiles (user_id, display_name) VALUES ($1, $2) RETURNING id",
                user_id, name) for name in ("Nora", "Adel")]
            await _note(conn, user_id, "milestone", "daily", profile_id=nora, code="4.holds_toy")
            await _note(conn, user_id, "milestone", "daily", profile_id=adel, code="4.holds_toy")
            await _note(conn, user_id, "milestone", "daily", profile_id=nora, code="4.runs")
            with pytest.raises(asyncpg.UniqueViolationError):
                await _note(conn, user_id, "milestone", "daily", profile_id=nora,
                            code="4.holds_toy")
        finally:
            await conn.close()

        # Down with a milestone in the table: it stops, and loses nothing.
        with pytest.raises(AssertionError, match="ck_observations_kind"):
            _alembic(database, "downgrade", "-1")  # asserts alembic's exit code
        conn = await _connect(database)
        try:
            assert await conn.fetchval("SELECT version_num FROM alembic_version") == REVISION
            assert await conn.fetchval(
                "SELECT count(*) FROM observations WHERE code IS NOT NULL") == 3
            # Without what only this revision can hold, it goes down and up again.
            await conn.execute(
                "DELETE FROM observations WHERE kind = 'milestone' OR source = 'daily'")
        finally:
            await conn.close()

        _alembic(database, "downgrade", "-1")
        conn = await _connect(database)
        try:
            assert await conn.fetchval("SELECT version_num FROM alembic_version") == PREVIOUS
            with pytest.raises(asyncpg.CheckViolationError):
                await _note(conn, user_id, "milestone", "agent")
        finally:
            await conn.close()
        assert "code" not in await _observation_columns(database)

        _alembic(database, "upgrade", REVISION)
        assert await _observation_columns(database) == {
            c.name for c in Observation.__table__.columns}
    finally:
        admin = await _connect(settings.postgres_db)
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        finally:
            await admin.close()
