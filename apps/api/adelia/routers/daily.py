"""`GET /daily` and `POST /daily/milestones`: the Día a día page (services/daily).

Not behind the paywall, like `GET /today` and `GET /history`: neither route
calls a model or spends anything, the lists are public and what she ticks is
her own record.

An id that is not a child of hers answers 404, as `POST /agent/turn` does,
never the default child and never the whole account.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from adelia.agent.graph import LOCAL_TZ
from adelia.auth import get_current_user_id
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
