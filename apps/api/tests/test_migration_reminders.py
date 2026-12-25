"""0033_reminders goes up, down and up again (2026-12-21).

Same method as tests/test_migration_milestones.py: a throwaway database on the
same server, never the shared dev one. One new table whose rows go with the
account or the child they belong to.
"""
from __future__ import annotations

import uuid

import pytest

from adelia.config import settings
from adelia.models import Reminder
from tests.pg_gate import PG_AVAILABLE
from tests.test_migration_chat_session_profile import _alembic, _connect
from tests.test_migration_usage_counters import _alembic_words

REVISION = "0033_reminders"
PREVIOUS = "0032_milestones"


def test_this_revision_is_the_only_head_and_follows_the_milestones():
    heads = _alembic_words("heads")
    chain = _alembic_words("history", "-r", f"{PREVIOUS}:{REVISION}")

    assert heads == [REVISION]
    assert [w.rstrip(",") for w in chain[:2]] == [PREVIOUS, REVISION]


async def _columns(conn) -> set[str]:
    return {r["column_name"] for r in await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'reminders'")}


@pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")
@pytest.mark.timeout(480)
async def test_upgrade_downgrade_upgrade_round_trip():
    database = f"adelia_mig_{uuid.uuid4().hex[:10]}"
    admin = await _connect(settings.postgres_db)
    try:
        await admin.execute(f'CREATE DATABASE "{database}"')
        try:
            _alembic(database, "upgrade", REVISION)
            conn = await _connect(database)
            try:
                # The table is the model, column for column.
                assert await _columns(conn) == {c.name for c in Reminder.__table__.columns}
                user = await conn.fetchval(
                    "INSERT INTO users (email) VALUES ($1) RETURNING id",
                    f"{uuid.uuid4().hex}@adelia.test")
                child = await conn.fetchval(
                    "INSERT INTO profiles (user_id, display_name, relationship) "
                    "VALUES ($1, 'Nora', 'child') RETURNING id", user)
                add = ("INSERT INTO reminders (user_id, profile_id, what, repeat, day) "
                       "VALUES ($1, $2, 'Baño', $3, current_date)")
                await conn.execute(add, user, child, "daily")
                with pytest.raises(Exception, match="ck_reminders_repeat"):
                    await conn.execute(add, user, child, "weekly")
                # Erasing the child erases what was to be remembered for them.
                await conn.execute("DELETE FROM profiles WHERE id = $1", child)
                assert await conn.fetchval("SELECT count(*) FROM reminders") == 0
            finally:
                await conn.close()

            _alembic(database, "downgrade", PREVIOUS)
            conn = await _connect(database)
            try:
                assert await _columns(conn) == set()
            finally:
                await conn.close()
            _alembic(database, "upgrade", "head")
        finally:
            await admin.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
    finally:
        await admin.close()
