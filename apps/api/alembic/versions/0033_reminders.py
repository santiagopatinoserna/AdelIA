"""Reminders: what has to be done today for a child.

Revision ID: 0033_reminders
Revises: 0032_milestones

Día a día (docs/specs/DIA_A_DIA.md), 2026-12-21: «la mamá dice que todo es su
carga mental». One table: a line a parent writes once («baño», «cita con la
pediatra a las 10:30»), for one child, every day or one day, with the day it
was last ticked and the day it last went out by Telegram. Days, not flags, so
nothing has to be reset at midnight.

Both keys cascade: erasing the account or the child erases the reminders. The
way down drops the table with what is in it; they are in her export
(services/data_export) for whoever wants them first.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0033_reminders"
down_revision: Union[str, None] = "0032_milestones"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE reminders (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            profile_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
            what VARCHAR(80) NOT NULL,
            at TIME,
            repeat VARCHAR(8) NOT NULL,
            day DATE NOT NULL,
            done_on DATE,
            sent_on DATE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_reminders_repeat CHECK (repeat IN ('daily', 'once'))
        )
        """
    )
    op.execute("CREATE INDEX ix_reminders_user_id ON reminders (user_id)")
    op.execute("CREATE INDEX ix_reminders_profile ON reminders (profile_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS reminders")
