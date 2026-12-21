"""0031_old_consultation_audio dates the recordings that had no end (2026-12-15).

Same method as tests/test_migration_birth_and_growth.py: a throwaway database
on the same server, never the shared dev one. It is a data migration, so the
test seeds one row of each kind before it runs and reads the dates after: which
recordings it dates, which it leaves alone, that a second run (also after the
sweep) writes nothing, and what the way down says it cannot return.
"""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from adelia.config import settings
from adelia.routers.documents import AUDIO_GRACE_PROCESSED, AUDIO_GRACE_UNPROCESSED
from tests.pg_gate import PG_AVAILABLE
from tests.test_migration_chat_session_profile import API_DIR, _connect
from tests.test_migration_usage_counters import _alembic_words

REVISION = "0031_old_consultation_audio"
PREVIOUS = "0030_birth_and_growth"


def test_this_revision_is_on_the_single_chain_and_follows_the_birth_data():
    """It was the only head until 0032_milestones followed it; that revision's
    own test now holds "the only head". What stays true here: one head, and
    this revision in its history, right after the birth data."""
    heads = _alembic_words("heads")
    chain = _alembic_words("history", "-r", f"{PREVIOUS}:{REVISION}")

    assert len(heads) == 1
    assert REVISION in _alembic_words("history", "-r", f"{REVISION}:{heads[0]}")
    assert [w.rstrip(",") for w in chain[:2]] == [PREVIOUS, REVISION]


def _alembic_says(database: str, *args: str) -> str:
    """What alembic prints while it runs: a person deploying reads only that."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args], cwd=API_DIR,
        env={**os.environ, "POSTGRES_DB": database}, capture_output=True, text=True, timeout=240)
    assert result.returncode == 0, result.stderr[-2000:]
    return result.stderr


async def _dates(database: str) -> dict[str, datetime | None]:
    """{the last piece of the key: its deletion date}."""
    conn = await _connect(database)
    try:
        return {r["s3_key"].rsplit("/", 1)[-1]: r["not_before"] for r in await conn.fetch(
            "SELECT s3_key, not_before FROM blob_tombstones")}
    finally:
        await conn.close()


async def _documents(database: str) -> dict[str, tuple]:
    """Everything the migration could touch by mistake, and the mark it leaves."""
    conn = await _connect(database)
    try:
        return {r["s3_key"].rsplit("/", 1)[-1]: (r["raw_text"], r["metadata"], r["deleted_at"])
                for r in await conn.fetch("SELECT * FROM documents")}
    finally:
        await conn.close()


@pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres")
@pytest.mark.timeout(480)
async def test_old_recordings_get_the_date_of_the_rule_in_force_and_only_they_do():
    database = f"adelia_mig_{uuid.uuid4().hex[:10]}"
    admin = await _connect(settings.postgres_db)
    try:
        await admin.execute(f'CREATE DATABASE "{database}"')
    finally:
        await admin.close()
    already = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    try:
        _alembic_says(database, "upgrade", PREVIOUS)
        conn = await _connect(database)
        try:
            user_id = await conn.fetchval(
                "INSERT INTO users (email) VALUES ('mig-audio@adelia.test') RETURNING id")

            async def seed(name: str, *, source="consulta", mime="audio/webm", text=None,
                           metadata=None, prefix="users", deleted=False) -> str:
                key = f"{prefix}/{user_id}/{name}"
                await conn.execute(
                    "INSERT INTO documents (id, user_id, source, mime_type, s3_key, raw_text, "
                    "metadata, created_at, deleted_at) VALUES "
                    "(gen_random_uuid(), $1, $2, $3, $4, $5, $6::jsonb, "
                    "now() - interval '200 days', CASE WHEN $7 THEN now() END)",
                    user_id, source, mime, key, text, metadata, deleted)
                return key

            # What it is for.
            await seed("transcrita", text="Peso 7,2 kg.", metadata='{"title": "Revisión"}')
            await seed("fallida")
            await seed("en-blanco", text="  \n", metadata="null")
            await seed("borrada", text="Todo bien.", metadata="{}", deleted=True)
            # What it must not touch.
            dated = await seed("con-fecha", text="Todo bien.")
            erased = await seed("cuenta-borrada", text="Todo bien.")
            await conn.execute(
                "INSERT INTO blob_tombstones (s3_key, not_before) VALUES ($1, $2), ($3, NULL)",
                dated, already, erased)
            await seed("ya-barrida", text="Todo bien.",
                       metadata='{"audio_deleted_scheduled": true}')
            await seed("audio-suyo", source="web", text="Nota.")
            await seed("informe", mime="application/pdf", text="Informe.")
            await seed("sin-fichero", prefix="demo", text="Guion.")
        finally:
            await conn.close()
        before = await _documents(database)

        start = datetime.now(timezone.utc)
        said = _alembic_says(database, "upgrade", REVISION)
        end = datetime.now(timezone.utc)

        assert "4 consultation recordings without a deletion date now have one" in said
        dates = await _dates(database)
        assert set(dates) == {"transcrita", "fallida", "en-blanco", "borrada",
                              "con-fecha", "cuenta-borrada"}
        slack = timedelta(seconds=5)  # two clocks: this process and the server
        for name, grace in (("transcrita", AUDIO_GRACE_PROCESSED),
                            ("borrada", AUDIO_GRACE_PROCESSED),
                            ("fallida", AUDIO_GRACE_UNPROCESSED),
                            ("en-blanco", AUDIO_GRACE_UNPROCESSED)):
            assert start + grace - slack <= dates[name] <= end + grace + slack, name
        # A date that was there keeps, and so does "delete it now".
        assert dates["con-fecha"] == already
        assert dates["cuenta-borrada"] is None

        after = await _documents(database)
        marked = {name for name in after if after[name][1] != before[name][1]}
        assert marked == {"transcrita", "fallida", "en-blanco", "borrada"}
        assert after["transcrita"][1] == (
            '{"title": "Revisión", "audio_deleted_scheduled": true}')
        for name in after:  # transcripts and erasures, as they were
            assert (after[name][0], after[name][2]) == (before[name][0], before[name][2]), name

        # Down: it says what it leaves and what nobody can return.
        said = _alembic_says(database, "downgrade", "-1")
        assert "cannot be returned" in said
        assert await _dates(database) == dates
        assert await _documents(database) == after

        # Up again: the same dates, not two days more.
        assert "0 consultation recordings" in _alembic_says(database, "upgrade", REVISION)
        assert await _dates(database) == dates

        # And after the sweep, which drops the row with the file, no new date:
        # the visit's page would say that a deleted audio waits for a retry.
        _alembic_says(database, "downgrade", "-1")
        conn = await _connect(database)
        try:
            await conn.execute(
                "DELETE FROM blob_tombstones WHERE s3_key NOT IN ($1, $2)", dated, erased)
        finally:
            await conn.close()
        assert "0 consultation recordings" in _alembic_says(database, "upgrade", REVISION)
        assert set(await _dates(database)) == {"con-fecha", "cuenta-borrada"}
    finally:
        admin = await _connect(settings.postgres_db)
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        finally:
            await admin.close()
