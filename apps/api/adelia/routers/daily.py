"""`GET /daily`, its milestones and its reminders: the Día a día page (services/daily,
services/reminders).

Not behind the paywall, like `GET /today` and `GET /history`: neither route
calls a model or spends anything, the lists are public and what she ticks is
her own record.

An id that is not a child of hers answers 404, as `POST /agent/turn` does,
never the default child and never the whole account.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from datetime import time as clock
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from adelia.agent.graph import LOCAL_TZ
from adelia.auth import get_current_user_id
from adelia.models import REMINDER_MAX_CHARS
from adelia.services import reminders
from adelia.services.daily import build_daily, set_milestone

router = APIRouter(prefix="/daily", tags=["daily"])


@router.get("")
async def get_daily(
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    profile_id: uuid.UUID | None = None,
    locale: str = "es",
):
    page = await build_daily(
        user_id=user_id, profile_id=profile_id, locale=locale, now=datetime.now(LOCAL_TZ)
    )
    if page is None:
        raise HTTPException(status_code=404, detail="profile_not_found")
    return page


class MilestoneTick(BaseModel):
    profile_id: uuid.UUID
    id: str = Field(min_length=3, max_length=48)
    done: bool
    locale: str = "es"


@router.post("/milestones")
async def tick_milestone(
    body: MilestoneTick,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    done = await set_milestone(
        user_id=user_id, profile_id=body.profile_id, milestone_id=body.id, done=body.done,
        locale=body.locale, now=datetime.now(LOCAL_TZ),
    )
    if done is None:
        raise HTTPException(status_code=404, detail="not_found")
    return {"id": body.id, "done": done}


class NewReminder(BaseModel):
    profile_id: uuid.UUID
    text: str = Field(min_length=1, max_length=REMINDER_MAX_CHARS)
    #: "HH:MM" in Madrid, or nothing: any time today.
    time: clock | None = None
    repeat: Literal["daily", "once"] = "once"
    locale: str = "es"


@router.post("/reminders", status_code=201)
async def add_reminder(
    body: NewReminder,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    """Write a reminder. 422 `red_flag` when the words are a warning sign: the
    page then sends the parent to the field that answers, and nothing is kept."""
    if not body.text.strip():
        raise HTTPException(status_code=422, detail="empty")
    try:
        item = await reminders.add(
            user_id=user_id, profile_id=body.profile_id, what=body.text, at=body.time,
            repeat=body.repeat, locale=body.locale, now=datetime.now(LOCAL_TZ))
    except reminders.RedFlagInReminder:
        raise HTTPException(status_code=422, detail="red_flag") from None
    except reminders.TooMany:
        raise HTTPException(status_code=409, detail="too_many") from None
    if item is None:
        raise HTTPException(status_code=404, detail="not_found")
    return item


class ReminderDone(BaseModel):
    done: bool


@router.post("/reminders/{reminder_id}/done")
async def tick_reminder(
    reminder_id: uuid.UUID,
    body: ReminderDone,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    done = await reminders.set_done(user_id=user_id, reminder_id=reminder_id, done=body.done,
                                    today=datetime.now(LOCAL_TZ).date())
    if done is None:
        raise HTTPException(status_code=404, detail="not_found")
    return {"id": str(reminder_id), "done": done}


@router.delete("/reminders/{reminder_id}", status_code=204)
async def delete_reminder(
    reminder_id: uuid.UUID,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
):
    if not await reminders.remove(user_id=user_id, reminder_id=reminder_id):
        raise HTTPException(status_code=404, detail="not_found")
