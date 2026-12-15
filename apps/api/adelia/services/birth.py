"""What she measured the day she was born, filled in on her child's sign-up form.

"Toda la info del bebé, desde el nacimiento" (docs/specs/ADELIA_SIMPLE.md, point
2). The form that registers a child asks, optionally, for the four numbers of
the discharge report: weight, length, head circumference and the weeks she was
born at. The first three are kept as notes of the day she was born, the same
rows a line like «al nacer pesó 3,2 kg» leaves (agent/record), so the curve,
the WHO percentile, "Hoy" and Historial read them with no second path. The
source says where they came from (`profile`), and the day carries no hour,
because nobody gave one (`timed` false, stored at midday like every day
without an hour).

The weeks are a fact about the child, not a measurement of a day: they live on
the profile (`profiles.gestational_weeks`) and move the age her growth is read
at (agent/pediatrics.growth_age).

Health data of a minor entered in a new place: the DPIA and the privacy policy
were updated with this module (2026-12-14).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from uuid import UUID

import sqlalchemy as sa
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from adelia.models import GESTATIONAL_WEEKS_MAX, GESTATIONAL_WEEKS_MIN

#: What a newborn can measure, wider than any healthy one: a baby born at 22
#: weeks weighs about 400 g, the heaviest on record about 6,5 kg. Outside these
#: the form made a mistake (a weight in kg typed where grams go), and a 422 is
#: kinder than a point at 3 kg x 1000 on her curve.
BIRTH_WEIGHT_G = (300, 7000)
BIRTH_LENGTH_CM = (20.0, 65.0)
BIRTH_HEAD_CM = (15.0, 45.0)
#: The words kept with each row. Never shown next to a number (Historial and the
#: answers print the kind and the value); they mark the row for whoever reads
#: the table.
BIRTH_TEXT = "al nacer"
SOURCE = "profile"


class BirthFields(BaseModel):
    """The optional part of a child's sign-up form. Every field may be absent."""

    birth_weight_g: int | None = Field(default=None, ge=BIRTH_WEIGHT_G[0], le=BIRTH_WEIGHT_G[1])
    birth_length_cm: float | None = Field(
        default=None, ge=BIRTH_LENGTH_CM[0], le=BIRTH_LENGTH_CM[1])
    birth_head_cm: float | None = Field(default=None, ge=BIRTH_HEAD_CM[0], le=BIRTH_HEAD_CM[1])
    gestational_weeks: int | None = Field(
        default=None, ge=GESTATIONAL_WEEKS_MIN, le=GESTATIONAL_WEEKS_MAX)

    def measurements(self) -> list[tuple[str, float, str]]:
        """(kind, value, unit) of what she filled in, in the units notes use."""
        out: list[tuple[str, float, str]] = []
        if self.birth_weight_g is not None:
            out.append(("weight", round(self.birth_weight_g / 1000, 3), "kg"))
        if self.birth_length_cm is not None:
            out.append(("length", round(self.birth_length_cm, 1), "cm"))
        if self.birth_head_cm is not None:
            out.append(("head", round(self.birth_head_cm, 1), "cm"))
        return out


def needs_birth_date(fields: BirthFields, born: date | None) -> bool:
    """A measurement at birth with no day of birth has no day to be kept on."""
    return born is None and bool(fields.measurements())


async def save_at_birth(
    session: AsyncSession, *, user_id: UUID, profile_id: UUID, born: date, fields: BirthFields,
) -> int:
    """Her measurements at birth as notes of that day. Flushes; the caller commits,
    in the same transaction as the profile, so a child is never left registered
    with half of what her mother typed."""
    from adelia.services.observations import add_observation

    at = _midday(born)
    rows = fields.measurements()
    for kind, value, unit in rows:
        await add_observation(
            session, user_id=user_id, profile_id=profile_id, kind=kind, value=value, unit=unit,
            text=BIRTH_TEXT, observed_at=at, source=SOURCE, timed=False,
        )
    return len(rows)


async def move_birth_notes(
    session: AsyncSession, *, user_id: UUID, profile_id: UUID, was: date | None, born: date,
) -> int:
    """Her measurements at birth follow a corrected date of birth. Flushes; the
    caller commits, in the same transaction as the profile.

    They are dated on the day she was born, so a date put right later left them
    on the old one: a birth weight two days before the birth, which no curve
    reads and Historial still shows (review of 2026-12-15). With the rows of the
    form go the ones she wrote herself («al nacer pesó 3,2 kg»), which
    agent/record dated the same way: kept on the old birthday at midday, with
    the birth in their words. Nothing else she noted depends on the date."""
    from adelia.agent.record import says_at_birth
    from adelia.models import Observation

    rows = (await session.execute(
        sa.select(Observation).where(
            Observation.user_id == user_id, Observation.profile_id == profile_id,
            sa.or_(Observation.source == SOURCE,
                   sa.and_(Observation.timed.is_(False),
                           Observation.observed_at == _midday(was or born))))
    )).scalars().all()
    moved = [r for r in rows if r.source == SOURCE or says_at_birth(r.text)]
    for row in moved:
        row.observed_at = _midday(born)
    await session.flush()
    return len(moved)


async def noted_on_birth_day(session: AsyncSession, *, user_id: UUID, profile_id: UUID,
                             born: date) -> list:
    """Her weight, length and head circumference noted on the day she was born, by
    the form or by her, oldest first. Only rows of this child, or of nobody when
    she is the only one (`Scope.where_counted`)."""
    from adelia.agent.graph import LOCAL_TZ
    from adelia.agent.record import GROWTH_UNITS
    from adelia.models import Observation
    from adelia.services.scope import Scope

    first = datetime.combine(born, time.min, tzinfo=LOCAL_TZ)
    last = datetime.combine(born + timedelta(days=1), time.min, tzinfo=LOCAL_TZ)
    return list((await session.scalars(
        sa.select(Observation)
        .where(*Scope(user_id, profile_id).where_counted(Observation),
               Observation.kind.in_(tuple(GROWTH_UNITS)), Observation.value.is_not(None),
               Observation.observed_at >= first, Observation.observed_at < last)
        .order_by(Observation.created_at, Observation.id)
    )).all())


async def note_at_birth(session: AsyncSession, *, user_id: UUID, profile_id: UUID, born: date,
                        draft) -> bool:
    """Her «Sí» to a measurement at birth that is already in her record: leave it, or
    put its number right. False when there is none and the caller must add it.
    Flushes; the caller commits.

    Checked again here and not only on the card: two taps, or a card that waited
    on screen while another device noted the same, each wrote a row. The child's
    row is locked first, so the second of two at once sees the first."""
    from adelia.agent.record import same_number
    from adelia.models import Profile

    await session.execute(
        sa.select(Profile.id).where(Profile.id == profile_id).with_for_update())
    rows = [row for row in await noted_on_birth_day(
        session, user_id=user_id, profile_id=profile_id, born=born) if row.kind == draft.kind]
    if any(same_number(draft.value, row.value, row.kind) for row in rows):
        return True
    untimed = [row for row in rows if not row.timed]
    if not untimed:
        return False
    untimed[-1].value, untimed[-1].text = draft.value, draft.text
    await session.flush()
    return True


def _midday(day: date) -> datetime:
    from adelia.agent.graph import LOCAL_TZ
    from adelia.agent.record import MIDDAY

    return datetime.combine(day, MIDDAY, tzinfo=LOCAL_TZ)


__all__ = ["BIRTH_TEXT", "BirthFields", "move_birth_notes", "needs_birth_date", "note_at_birth",
           "noted_on_birth_day", "save_at_birth"]
