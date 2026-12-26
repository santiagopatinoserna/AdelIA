"""Milestones she ticks on the Día a día page.

Revision ID: 0032_milestones
Revises: 0031_old_consultation_audio

Día a día (docs/specs/DIA_A_DIA.md) lists what most children do by each age and
lets her say «ya lo hace». What she says is a note like any other, so Historial,
the export and the erasure read it with the code that already reads the rest
(the reasoning of 0030 for the measurements at birth). Three things the record
could not hold:

* `milestone` as a kind of note.
* `daily` as a source: it was ticked on that page, not written in the field.
* `observations.code`: which entry of the list the note ticks. Her words go in
  `text`, in the language she read them in, and a sentence cannot be matched
  back to a list that exists in three languages. One per child, by a partial
  unique index, so two taps (or two phones) leave one note.

The CHECK constraints are rewritten rather than dropped, as in 0030. The way
down refuses to guess what a `milestone` note should become: it fails on the
constraint before it touches anything. Where no such row exists it goes
through and drops the column, which by then holds nothing.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0032_milestones"
down_revision: Union[str, None] = "0031_old_consultation_audio"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_KINDS_BEFORE = ("temperature", "feed", "sleep", "stool", "nappy", "weight", "length", "head",
                 "symptom", "medication", "vaccine", "note")
_KINDS = (*_KINDS_BEFORE, "milestone")
_SOURCES_BEFORE = ("agent", "chat", "telegram", "profile")
_SOURCES = (*_SOURCES_BEFORE, "daily")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _checks(kinds: tuple[str, ...], sources: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE observations DROP CONSTRAINT ck_observations_kind")
    op.execute("ALTER TABLE observations DROP CONSTRAINT ck_observations_source")
    op.execute(
        "ALTER TABLE observations ADD CONSTRAINT ck_observations_kind "
        f"CHECK (kind IN ({_in(kinds)}))"
    )
    op.execute(
        "ALTER TABLE observations ADD CONSTRAINT ck_observations_source "
        f"CHECK (source IN ({_in(sources)}))"
    )


def upgrade() -> None:
    _checks(_KINDS, _SOURCES)
    op.execute("ALTER TABLE observations ADD COLUMN code VARCHAR(48)")
    op.execute(
        "CREATE UNIQUE INDEX uq_observations_profile_code ON observations (profile_id, code) "
        "WHERE code IS NOT NULL"
    )


def downgrade() -> None:
    # First, so a database that already holds a milestone stops here.
    _checks(_KINDS_BEFORE, _SOURCES_BEFORE)
    op.execute("DROP INDEX IF EXISTS uq_observations_profile_code")
    op.execute("ALTER TABLE observations DROP COLUMN IF EXISTS code")
