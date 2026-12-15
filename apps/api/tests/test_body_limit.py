"""A document upload past 50 MB stops at the byte that passes it (2026-12-15).

The app is driven as an ASGI callable and not through an HTTP client, because what is
under test is how much of the body it asks for: a client hands over all of it.
"""
from __future__ import annotations

import json

import pytest

from adelia.main import app
from adelia.routers.documents import MAX_UPLOAD_BYTES, MAX_UPLOAD_FORM_BYTES

MB = 1024 * 1024
BOUNDARY = "adelia"
HEAD = (f"--{BOUNDARY}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.pdf\"\r\n"
        "Content-Type: application/pdf\r\n\r\n").encode()
TAIL = f"\r\n--{BOUNDARY}--\r\n".encode()


async def _send(chunks, *, declared: int | None = None) -> tuple[int, dict, int]:
    """POST /documents with these pieces of body: status, answer, bytes it read."""
    headers = [(b"host", b"test"),
               (b"content-type", f"multipart/form-data; boundary={BOUNDARY}".encode())]
    if declared is not None:
        headers.append((b"content-length", str(declared).encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
             "method": "POST", "scheme": "http", "path": "/documents", "raw_path": b"/documents",
             "query_string": b"", "headers": headers, "client": ("127.0.0.1", 1),
             "server": ("test", 80), "root_path": ""}
    pieces, read, said = iter(chunks), 0, []

    async def receive():
        nonlocal read
        piece = next(pieces, None)
        if piece is None:
            return {"type": "http.request", "body": b"", "more_body": False}
        read += len(piece)
        return {"type": "http.request", "body": piece, "more_body": True}

    async def send(message):
        said.append(message)

    await app(scope, receive, send)
    status = next(m["status"] for m in said if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in said if m["type"] == "http.response.body")
    return status, json.loads(body), read


def _endless(limit_mb: int = 400):
    """A file that goes on well past the ceiling, one megabyte at a time."""
    yield HEAD
    for _ in range(limit_mb):
        yield b"\0" * MB


async def test_a_body_that_declares_too_much_is_not_read_at_all():
    status, said, read = await _send(_endless(), declared=MAX_UPLOAD_FORM_BYTES + 1)
    assert (status, read) == (413, 0)
    assert said["detail"] == "File exceeds 50 MB limit"


@pytest.mark.parametrize("declared", [None, 1000])
async def test_a_body_that_does_not_say_or_lies_is_cut_at_the_ceiling(declared):
    status, said, read = await _send(_endless(), declared=declared)
    assert status == 413
    assert said["detail"] == "File exceeds 50 MB limit"
    # The megabyte that passes the ceiling is the last one it asked for, of 400.
    assert MAX_UPLOAD_FORM_BYTES < read <= MAX_UPLOAD_FORM_BYTES + MB


async def test_a_file_at_the_ceiling_is_let_through_to_the_rest_of_the_checks():
    """Exactly 50 MB: the form around it does not count against the file, and what
    answers is the next check, which is that nobody signed in."""
    status, _, read = await _send([HEAD, *[b"\0" * MB] * (MAX_UPLOAD_BYTES // MB), TAIL])
    assert status in (401, 403)
    assert read == len(HEAD) + MAX_UPLOAD_BYTES + len(TAIL)
