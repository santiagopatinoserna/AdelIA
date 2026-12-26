"""services/audio_length: how long a recording lasts, without decoding it.

The four files in fixtures/dictation are real recordings of a tone, about a second
each: Chrome's MediaRecorder (chrome.webm), AVAssetWriter, the writer under
Safari's (apple.mp4), and ffmpeg for the two shapes those do not cover, an MP4
in fragments and an Ogg. Nobody's voice is in them.
"""
from __future__ import annotations

import struct
from pathlib import Path

import pytest

from adelia.services import audio_length

RECORDINGS = Path(__file__).parent / "fixtures" / "dictation"


def _size(n: int, width: int = 4) -> bytes:
    return ((1 << 7 * width) | n).to_bytes(width, "big")


def webm(seconds: float, *, pad: bytes = b"tone", step_ms: int = 60) -> bytes:
    """A WebM as a browser writes it live: no duration anywhere, "unknown" sizes,
    one block every 60 ms, a cluster every 30 s. For the tests of the route too."""
    unknown = b"\x01" + b"\xff" * 7
    out = [b"\x1aE\xdf\xa3\x80", b"\x18\x53\x80\x67" + unknown,
           b"\x15\x49\xa9\x66" + _size(7), b"\x2a\xd7\xb1\x83" + (1_000_000).to_bytes(3, "big")]
    for ms in range(0, int(seconds * 1000) + 1, step_ms):
        if ms % 30_000 == 0:
            out.append(b"\x1f\x43\xb6\x75" + unknown + b"\xe7\x84" + ms.to_bytes(4, "big"))
        block = b"\x81" + struct.pack(">h", ms % 30_000) + b"\x80" + pad
        out.append(b"\xa3" + _size(len(block)) + block)
    return b"".join(out)


def _box(kind: bytes, *inside: bytes) -> bytes:
    body = b"".join(inside)
    return struct.pack(">I4s", len(body) + 8, kind) + body


def _mp4(*boxes: bytes) -> bytes:
    return _box(b"ftyp", b"isom\0\0\0\0") + b"".join(boxes)


@pytest.mark.parametrize("name, length", [
    ("chrome.webm", 0.84), ("apple.mp4", 1.07), ("fragments.mp4", 1.02), ("opus.ogg", 1.01)])
def test_a_real_recording_says_how_long_it_is(name, length):
    assert audio_length.seconds((RECORDINGS / name).read_bytes()) == pytest.approx(length, abs=0.03)


@pytest.mark.parametrize("length", [3.0, 120.0, 151.2, 2100.0])
def test_a_live_webm_is_as_long_as_its_last_block(length):
    """2 100 s is the case of the review: 35 minutes of Opus in under 4 MB."""
    assert audio_length.seconds(webm(length)) == pytest.approx(length, abs=0.06)


def test_a_recording_with_no_sound_is_zero_seconds_not_unknown():
    """She let go at once: the header and nothing after it."""
    header = webm(1)[:webm(1).index(b"\x1f\x43\xb6\x75")]
    assert audio_length.seconds(header) == 0.0


def test_the_fragments_of_an_mp4_add_up():
    """Live, the header says zero and each fragment brings its samples, with one
    length for all of them or one each."""
    scale = struct.pack(">IIII", 0, 0, 48_000, 0)
    moov = _box(b"moov", _box(b"mvhd", b"\0" * 4, scale), _box(b"trak", _box(b"mdia", _box(
        b"mdhd", b"\0" * 4, scale))), _box(b"mvex", _box(
            b"trex", struct.pack(">IIIII", 0, 1, 1, 1024, 0))))
    same = _box(b"moof", _box(b"traf", _box(b"tfhd", struct.pack(">II", 0, 1)),
                              _box(b"trun", struct.pack(">II", 0, 4_000))))
    own = _box(b"moof", _box(b"traf", _box(b"tfhd", struct.pack(">II", 0x08, 1), struct.pack(
        ">I", 1024)), _box(b"trun", struct.pack(">IIII", 0x100, 2, 48_000, 24_000))))
    assert audio_length.seconds(_mp4(moov)) == 0.0
    assert audio_length.seconds(_mp4(moov, same, own)) == pytest.approx(4_000 * 1024 / 48_000 + 1.5)


@pytest.mark.parametrize("body", [
    b"", b"\0" * 5_000, b"ID3\x04 an mp3", b"RIFF\x24\0\0\0WAVEfmt ", b"OggS" + b"\0" * 60,
    b"\x1aE\xdf\xa3", b"\x1aE\xdf\xa3\x80\x00\x00", _mp4(), _mp4(_box(b"mdat", b"x" * 40))])
def test_what_does_not_say_its_length_is_unknown(body):
    assert audio_length.seconds(body) in (None, 0.0)
    if not body.startswith(b"\x1aE\xdf\xa3"):
        assert audio_length.seconds(body) is None


def test_a_file_made_to_keep_the_server_busy_is_given_up_on():
    """Two megabytes of empty elements, and fragments that claim more samples than
    they carry, over and over: both would be read for seconds, with the event loop
    of everybody waiting."""
    import time

    empty = webm(0) + b"\xec\x80" * 1_000_000
    liar = _box(b"trun", struct.pack(">II", 0x100, 30_000))
    fragments = _mp4(_box(b"mvhd", b"\0" * 12, struct.pack(">II", 1, 1)), liar * 100_000)
    began = time.perf_counter()
    assert audio_length.seconds(empty) is None
    assert audio_length.seconds(fragments) is None
    assert time.perf_counter() - began < 2
