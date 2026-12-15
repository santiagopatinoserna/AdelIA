"""How long a recording lasts, read from its container and without decoding it.

Written for the dictation of the panel (routers/agent.post_dictation, review of
2026-12-15). The two minutes were only the browser's: the API counted bytes, and
in the 4 MB it took fit some 35 minutes of Opus, while the DPIA gave the two
minutes as a fact. Bytes cannot say how long somebody talks, so this reads the
times a recorder writes anyway.

The containers MediaRecorder gives a browser, and nothing else: WebM (Chrome,
Firefox, recent Safari), MP4 (Safari) and Ogg (older Firefox). None says its
length up front when it is recorded live, so it comes from the sound itself: the
last timestamp of a WebM, the samples of every fragment of an MP4, the position
of the last page of an Ogg. No library does it here: none is installed, and this
reads about six fields of each.

`seconds()` answers None when it cannot tell, never a guess, and the caller
refuses it. 0.0 is a recording with no sound in it: she let go at once. The times
are what the file says of itself: a file made to lie is caught by what the
transcriber bills (routers/agent).
"""
from __future__ import annotations

import struct

#: Elements read before giving up. Two and a half minutes of Opus are 7 500
#: blocks at 20 ms each; a file of millions of empty elements is not a
#: recording, and reading it would hold the event loop for everybody.
MAX_ELEMENTS = 40_000

_EBML = b"\x1aE\xdf\xa3"
_SEGMENT, _INFO, _CLUSTER, _BLOCK_GROUP = 0x18538067, 0x1549A966, 0x1F43B675, 0xA0
_SCALE, _TIMECODE, _SIMPLE_BLOCK, _BLOCK = 0x2AD7B1, 0xE7, 0xA3, 0xA1
#: The boxes that hold the ones read: entered, every other one skipped.
_BOXES = {b"moov", b"trak", b"mdia", b"mvex", b"moof", b"traf"}


def seconds(body: bytes) -> float | None:
    """Seconds of a WebM, an MP4 or an Ogg, None for anything else or a file that
    says nothing of its length."""
    try:
        if body.startswith(_EBML):
            return _webm(body)
        if body[4:8] == b"ftyp":
            return _mp4(body)
        if body.startswith(b"OggS"):
            return _ogg(body)
    except (struct.error, IndexError, ZeroDivisionError):
        pass
    return None


def _vint(body: bytes, at: int, *, keep_marker: bool) -> tuple[int, int, bool]:
    """(value, next position, whether the size is "unknown") of an EBML number."""
    first = body[at]
    length = 9 - first.bit_length()
    if length > 8:
        raise IndexError("not an EBML number")
    raw = int.from_bytes(body[at:at + length], "big")
    bare = raw & ((1 << 7 * length) - 1)
    return raw if keep_marker else bare, at + length, bare == (1 << 7 * length) - 1


def _webm(body: bytes) -> float | None:
    scale, cluster = 1_000_000, 0
    first: int | None = None
    last = at = 0
    for _ in range(MAX_ELEMENTS):
        if at >= len(body):
            break
        kind, at, _ = _vint(body, at, keep_marker=True)
        size, at, unknown = _vint(body, at, keep_marker=False)
        if kind in (_SEGMENT, _INFO, _CLUSTER, _BLOCK_GROUP):
            continue  # entered, whatever size it says: live, it is "unknown"
        if unknown:
            return None
        if kind == _SCALE:
            scale = int.from_bytes(body[at:at + size], "big")
        elif kind == _TIMECODE:
            cluster = int.from_bytes(body[at:at + size], "big")
        elif kind in (_SIMPLE_BLOCK, _BLOCK):
            _, time_at, _ = _vint(body, at, keep_marker=False)
            stamp = cluster + struct.unpack_from(">h", body, time_at)[0]
            first = stamp if first is None else min(first, stamp)
            last = max(last, stamp)
        at += size
    else:
        return None
    return 0.0 if first is None else (last - first) * scale / 1e9


def _mp4(body: bytes) -> float | None:
    """The longer of what the header says and what the fragments add up to: a file
    recorded live has a header of length zero and its sound in the fragments."""
    said: float | None = None
    media_scale = default = per_sample = ticks = at = 0
    for _ in range(MAX_ELEMENTS):
        if at + 8 > len(body):
            break
        size, kind = struct.unpack_from(">I4s", body, at)
        inside = at + 8
        if size == 1:
            size = struct.unpack_from(">Q", body, inside)[0]
            inside += 8
        if kind in _BOXES:
            at = inside
            continue
        if kind in (b"mvhd", b"mdhd"):
            wide = body[inside] == 1
            scale, length = struct.unpack_from(
                ">IQ" if wide else ">II", body, inside + (20 if wide else 12))
            # All ones is "unknown" in both widths.
            if length != (1 << (64 if wide else 32)) - 1:
                said = max(said or 0.0, length / scale)
            if kind == b"mdhd":
                media_scale = scale
        elif kind == b"trex":
            default = struct.unpack_from(">I", body, inside + 12)[0]
        elif kind == b"tfhd":
            per_sample = _fragment_default(body, inside) or default
        elif kind == b"trun":
            ticks += _run_ticks(body, inside, at + size if size else len(body),
                                per_sample or default)
        if size == 0:
            break  # "until the end of the file"
        if size < 8:
            return None
        at += size
    else:
        return None
    return None if said is None else max(said, ticks / media_scale if ticks else 0.0)


def _fragment_default(body: bytes, at: int) -> int:
    flags = int.from_bytes(body[at + 1:at + 4], "big")
    if not flags & 0x08:
        return 0
    skip = 8 + (8 if flags & 0x01 else 0) + (4 if flags & 0x02 else 0)
    return struct.unpack_from(">I", body, at + skip)[0]


def _run_ticks(body: bytes, at: int, end: int, per_sample: int) -> int:
    flags = int.from_bytes(body[at + 1:at + 4], "big")
    samples = struct.unpack_from(">I", body, at + 4)[0]
    if not flags & 0x100:
        return samples * per_sample
    row = 4 * sum(bool(flags & bit) for bit in (0x100, 0x200, 0x400, 0x800))
    start = at + 8 + (4 if flags & 0x01 else 0) + (4 if flags & 0x04 else 0)
    if start + samples * row > end:
        # Rows past their own box: read, thousands of small boxes would go over
        # the same bytes again and again.
        raise IndexError("more samples than the box holds")
    return sum(struct.unpack_from(">I", body, start + i * row)[0] for i in range(samples))


def _ogg(body: bytes) -> float | None:
    """Opus only, what Firefox writes: its pages count 48 000 samples a second."""
    last = at = 0
    for _ in range(MAX_ELEMENTS):
        if at + 27 > len(body):
            break
        if body[at:at + 4] != b"OggS":
            return None
        pages = body[at + 26]
        sound = at + 27 + pages
        if at == 0 and body[sound:sound + 8] != b"OpusHead":
            return None
        position = struct.unpack_from("<q", body, at + 6)[0]
        last = max(last, position)  # -1 on a page where no packet ends
        at = sound + sum(body[at + 27:sound])
    else:
        return None
    return last / 48_000


__all__ = ["seconds"]
