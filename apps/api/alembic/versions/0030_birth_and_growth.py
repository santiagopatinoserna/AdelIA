"""Length, head circumference, and the weeks she was born at.

Revision ID: 0030_birth_and_growth
Revises: 0029_observation_timed

"Toda la info del bebé, desde el nacimiento" (docs/specs/ADELIA_SIMPLE.md,
second point of its order of work). Three things the record could not hold:

* `length` and `head` as kinds of note. A check-up gives three numbers, weight,
  length and head circumference, and only the first had a place; «ya mide 72
  cm» was routed to the record node and kept as a sentence with no number.
* `profile` as a source: the measurements at birth she fills in on her child's
  sign-up form are stored as notes of the day she was born, and the source
  says they came from that form and not from a line she wrote.
* `profiles.gestational_weeks`. A baby born before 37 weeks is read against
  WHO's tables at her corrected age until she is two (agent/pediatrics): at
  her chronological age a healthy 32-weeker sits under the lowest line for
  months. NULL means nobody said, which reads as born at term.

The CHECK constraints are rewritten rather than dropped: the kinds and sources
stay a closed list here and in models.py, as 0023 set them. No note is lost
going back: downgrade refuses to guess what a `length` note should become and
fails on the constraint instead, before it touches anything. Where no such row
exists it goes through, and it DROPS `profiles.gestational_weeks` with whatever
was typed in it: the weeks of a premature child are gone, and upgrading again
brings the column back empty. Export them first.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0030_birth_and_growth"
down_revision: Union[str, None] = "0029_observation_timed"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_KINDS_BEFORE = ("temperature", "feed", "sleep", "stool", "nappy", "weight",
                 "symptom", "medication", "vaccine", "note")
_KINDS = ("temperature", "feed", "sleep", "stool", "nappy", "weight", "length", "head",
          "symptom", "medication", "vaccine", "note")
_SOURCES_BEFORE = ("agent", "chat", "telegram")
_SOURCES = ("agent", "chat", "telegram", "profile")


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
    op.execute("ALTER TABLE profiles ADD COLUMN gestational_weeks SMALLINT")
    op.execute(
        "ALTER TABLE profiles ADD CONSTRAINT ck_profiles_gestational_weeks "
        "CHECK (gestational_weeks IS NULL OR gestational_weeks BETWEEN 22 AND 44)"
    )


def downgrade() -> None:
    # First, so a database that already holds a length note stops here.
    _checks(_KINDS_BEFORE, _SOURCES_BEFORE)
    op.execute("ALTER TABLE profiles DROP CONSTRAINT IF EXISTS ck_profiles_gestational_weeks")
    op.execute("ALTER TABLE profiles DROP COLUMN IF EXISTS gestational_weeks")
