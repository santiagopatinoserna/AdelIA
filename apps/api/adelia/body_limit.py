"""A ceiling on a request's body, held while it arrives and not after.

FastAPI parses a multipart form whole before the route runs: past one megabyte it
spools the file to a temporary one, and only then does the endpoint get to ask how
big it was. `POST /documents` said "50 MB" and read every byte anybody sent first,
to disk and then, with `file.read()`, into memory (decided 2026-12-15). The form is
also parsed before the dependencies run, so the caller did not even need an account.

The dictation route reads its body by hand (routers/agent._body_within), which it can
because its audio is the whole body. Here the form parser has to do the reading, so
the ceiling goes between it and the wire: the bytes are counted as they come and the
request ends with a 413 at the one that passes.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, Response
from fastapi.routing import APIRoute


def capped_route(limit: int, detail: str) -> type[APIRoute]:
    """A `route_class` whose requests may carry `limit` bytes of body at most."""

    class CappedRoute(APIRoute):
        def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
            handler = super().get_route_handler()

            async def capped(request: Request) -> Response:
                declared = request.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > limit:
                    raise HTTPException(status_code=413, detail=detail)
                taken = 0

                async def receive():
                    # A body sent in chunks declares no length, and one that does
                    # can lie: what counts is what arrives.
                    nonlocal taken
                    message = await request.receive()
                    taken += len(message.get("body", b""))
                    if taken > limit:
                        raise HTTPException(status_code=413, detail=detail)
                    return message

                return await handler(Request(request.scope, receive))

            return capped

    return CappedRoute
