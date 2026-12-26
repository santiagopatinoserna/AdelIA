"""scripts/blob_archive.py: her original files out of storage and back (2026-11-24).

The offsite backup copies the database with pg_dump and the files with this
script. It must carry exactly what a mother can get back (the rule of
GET /documents/{id}/file), never the consultation audio the DPIA deletes after
48 h, survive a lost blob, refuse an archive that changed, and put every file
back byte for byte. PG and MinIO.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from adelia.models import BlobTombstone, Document
from adelia.routers.documents import _original_is_kept
from adelia.storage import S3Storage

from tests.db_helpers import make_user
from tests.pg_gate import PG_AVAILABLE

API_DIR = Path(__file__).parents[1]
sys.path.insert(0, str(API_DIR / "scripts"))
import blob_archive  # noqa: E402

pytestmark = pytest.mark.skipif(not PG_AVAILABLE, reason="needs Postgres and MinIO")

PDF = b"%PDF-1.4\n% informe\n" + bytes(range(256)) * 4
JPEG = b"\xff\xd8\xff" + bytes(range(255, -1, -1)) * 3


async def _doc(user_id, name, mime, *, body=None, source="web", deleted=False,
               expires_in=None, key=None, metadata=None) -> tuple[uuid.UUID, str]:
    from adelia.db import AsyncSessionLocal

    key = key or f"users/{user_id}/{uuid.uuid4()}-{name}"
    if body is not None:
        await S3Storage().put_object(key, io.BytesIO(body), content_type=mime)
    doc_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as session:
        session.add(Document(
            id=doc_id, user_id=user_id, source=source, mime_type=mime, s3_key=key,
            raw_text=None, processed_at=now, deleted_at=now if deleted else None,
            document_metadata=metadata,
        ))
        if expires_in is not None:
            session.add(BlobTombstone(s3_key=key, not_before=now + expires_in))
        await session.commit()
    return doc_id, key


async def _family() -> tuple[uuid.UUID, dict[str, tuple[uuid.UUID, str]]]:
    user_id = await make_user()
    docs = {
        "pdf": await _doc(user_id, "analitica.pdf", "application/pdf", body=PDF),
        "photo": await _doc(user_id, "cartilla.jpg", "image/jpeg", body=JPEG),
        "visit": await _doc(user_id, "consulta.webm", "audio/webm", body=b"visit",
                            source="consulta", expires_in=timedelta(hours=48)),
        "voice": await _doc(user_id, "diario.ogg", "audio/ogg", body=b"voice",
                            source="manual", expires_in=timedelta(days=7)),
        "erased": await _doc(user_id, "borrado.pdf", "application/pdf", body=PDF,
                             deleted=True),
        "lost": await _doc(user_id, "perdido.pdf", "application/pdf"),
        # Each of the rows below is kept out by ONE clause of the rule. Until the
        # review of 2026-12-14 the only consultation here also had a tombstone, so
        # deleting `source != "consulta"` from the export left every test green:
        # the audit 1.9 recording, in storage with no deletion date, would have
        # gone to GitHub for 30 days.
        "old_visit": await _doc(user_id, "consulta-vieja.webm", "audio/webm",
                                body=b"old-visit", source="consulta"),
        # Rows with no file behind them, never "lost" (see _original_is_kept).
        "demo": await _doc(user_id, "Informe.txt", "text/plain",
                           metadata={"demo_seed": True}),
        "health_import": await _doc(user_id, "export.xml", "application/xml",
                                    source="manual",
                                    key=f"apple-health-import/{uuid.uuid4()}.xml"),
        "ccd_import": await _doc(user_id, "ccd.xml", "application/xml", source="manual",
                                 key=f"ccd-import/{uuid.uuid4()}.xml"),
        "swept_voice": await _doc(user_id, "diario-viejo.ogg", "audio/ogg", source="manual",
                                  metadata={"audio_deleted_scheduled": True}),
    }
    return user_id, docs


def _manifest(archive: bytes) -> dict:
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r") as tar:
        return json.loads(tar.extractfile(blob_archive.MANIFEST).read())


async def test_the_archive_carries_what_she_can_get_back_and_nothing_else():
    user_id, docs = await _family()
    out = io.BytesIO()

    report = await blob_archive.export(out, only_users=[user_id])

    manifest = _manifest(out.getvalue())
    assert {f["key"] for f in manifest["files"]} == {docs["pdf"][1], docs["photo"][1]}
    # Listed, not fatal: one lost blob must not stop the backup of the rest.
    assert [m["key"] for m in manifest["missing"]] == [docs["lost"][1]]
    assert report == {"files": 2, "missing": 1, "bytes": len(PDF) + len(JPEG)}


async def test_the_rule_is_the_one_get_file_uses():
    """What the backup keeps and what GET /documents/{id}/file serves must never
    drift apart: one says "your original is safe", the other proves it."""
    from adelia.db import AsyncSessionLocal

    user_id, docs = await _family()
    kept = {key for key, _, _ in await blob_archive.kept_originals([user_id])}

    async with AsyncSessionLocal() as db:
        for name, (doc_id, key) in docs.items():
            doc = await db.get(Document, doc_id)
            served = doc.deleted_at is None and await _original_is_kept(db, doc)
            assert (key in kept) == served, name
    assert {name for name, (_, key) in docs.items() if key in kept} == {"pdf", "photo", "lost"}


async def test_the_drill_reads_the_same_rule_in_sql():
    """scripts/adelia_backup.py checks a restored database with its own copy of the
    rule, in SQL, because it runs where the app is not installed. A third copy
    nothing compared: a clause added to the other two and not to it would make
    every drill fail, or pass while originals are missing."""
    import importlib.util

    import sqlalchemy as sa

    from adelia.db import AsyncSessionLocal

    spec = importlib.util.spec_from_file_location(
        "adelia_backup_for_the_rule", API_DIR.parents[1] / "scripts" / "adelia_backup.py")
    backup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup)

    user_id, docs = await _family()
    kept = {key for key, _, _ in await blob_archive.kept_originals([user_id])}
    mine = {key for _, key in docs.values()}

    async with AsyncSessionLocal() as db:
        in_sql = set((await db.scalars(sa.text(backup.KEPT_ORIGINALS_SQL))).all()) & mine

    assert in_sql == kept


async def test_every_file_comes_back_byte_for_byte_into_another_bucket():
    user_id, docs = await _family()
    archive = io.BytesIO()
    await blob_archive.export(archive, only_users=[user_id])
    archive.seek(0)
    bucket = f"adelia-restore-test-{uuid.uuid4().hex[:12]}"
    target = S3Storage(bucket)
    await target.ensure_bucket()
    try:
        report = await blob_archive.restore(archive, storage=target)

        assert report["files"] == 2
        for name, expected, mime in (("pdf", PDF, "application/pdf"),
                                     ("photo", JPEG, "image/jpeg")):
            got = target._client.get_object(Bucket=bucket, Key=docs[name][1])
            assert got["Body"].read() == expected
            assert got["ContentType"] == mime
    finally:
        listed = target._client.list_objects_v2(Bucket=bucket).get("Contents", [])
        for obj in listed:
            target._client.delete_object(Bucket=bucket, Key=obj["Key"])
        target._client.delete_bucket(Bucket=bucket)


async def test_a_changed_byte_or_a_cut_archive_is_refused():
    user_id, _ = await _family()
    archive = io.BytesIO()
    await blob_archive.export(archive, only_users=[user_id])
    raw = archive.getvalue()

    flipped = bytearray(raw)
    at = raw.index(PDF[:40]) + 30
    flipped[at] ^= 0xFF
    with pytest.raises(blob_archive.ArchiveMismatch, match="checksum"):
        blob_archive.verify(io.BytesIO(bytes(flipped)))

    # Cut before the manifest: what a full disk or a killed process leaves.
    cut = raw[: raw.index(b"manifest.json") - 512]
    with pytest.raises((blob_archive.ArchiveMismatch, tarfile.ReadError)):
        blob_archive.verify(io.BytesIO(cut))

    assert blob_archive.verify(io.BytesIO(raw))["files"] == 2


async def test_a_file_taken_out_of_the_archive_is_refused_by_the_manifest():
    """The two cases above are caught before the manifest is ever compared (a file's
    own checksum, a member cut in half). With the comparison deleted, an archive with
    a whole file removed still verified as "1 files": the check that says every
    original is there was the one nothing exercised (review of 2026-12-14)."""
    user_id, docs = await _family()
    archive = io.BytesIO()
    await blob_archive.export(archive, only_users=[user_id])
    raw = archive.getvalue()

    without_photo = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r") as src, \
         tarfile.open(fileobj=without_photo, mode="w", format=tarfile.PAX_FORMAT) as dst:
        for member in src:
            if member.name != blob_archive.OBJECTS + docs["photo"][1]:
                dst.addfile(member, src.extractfile(member))
    with pytest.raises(blob_archive.ArchiveMismatch, match="1 files differ from the manifest"):
        blob_archive.verify(io.BytesIO(without_photo.getvalue()))

    # Cut exactly where the manifest would start: every file whole, no list of them.
    headless = raw[: raw.index(b"manifest.json")]
    with pytest.raises(blob_archive.ArchiveMismatch, match="no manifest"):
        blob_archive.verify(io.BytesIO(headless))


async def test_a_storage_that_cannot_be_reached_is_reported_without_a_key(monkeypatch):
    """botocore puts the URL it could not reach in its message, and the URL of a
    file is its key: the account id and the name she gave it. That line went to
    stderr, and the backup copies the last line of stderr into the server journal."""
    from botocore.exceptions import EndpointConnectionError

    user_id, docs = await _family()

    async def unreachable(self, key):
        raise EndpointConnectionError(endpoint_url=f"http://minio:9000/adelia/{key}")

    monkeypatch.setattr(S3Storage, "get_object", unreachable)
    out, err = io.BytesIO(), io.StringIO()

    code = await blob_archive.run(["export", "--user", str(user_id)], stdout=out, stderr=err)

    assert code == blob_archive.STORAGE_DOWN
    assert "EndpointConnectionError" in err.getvalue()
    assert str(user_id) not in err.getvalue() and "analitica" not in err.getvalue()
    assert "minio" not in err.getvalue()


def test_an_empty_bucket_name_is_refused_not_read_as_the_apps_bucket():
    """S3Storage("") falls back to the app's own bucket: a restore drill whose
    shell variable was empty would have written the old files over the live ones."""
    with pytest.raises(SystemExit) as refused:
        blob_archive.parse_args(["import", "--bucket", ""])
    assert refused.value.code == 2
    assert blob_archive.parse_args(["import", "--bucket", "drill"]).bucket == "drill"
    assert blob_archive.parse_args(["import"]).bucket is None


async def test_the_command_line_keeps_stdout_a_clean_tar_and_prints_only_counts():
    """The backup pipes stdout straight into the encrypted bundle: one log line
    there would corrupt it. And stderr lands in the server journal: counts only."""
    user_id, docs = await _family()
    script = API_DIR / "scripts" / "blob_archive.py"
    env = {**os.environ, "PYTHONPATH": str(API_DIR)}

    exported = subprocess.run(
        [sys.executable, str(script), "export", "--user", str(user_id)],
        capture_output=True, env=env, timeout=60, check=True,
    )
    checked = subprocess.run(
        [sys.executable, str(script), "verify"],
        input=exported.stdout, capture_output=True, env=env, timeout=60,
    )

    assert _manifest(exported.stdout)["files"][0]["key"] == docs["pdf"][1]
    assert checked.returncode == 0
    for line in (exported.stderr + checked.stderr).decode().splitlines():
        assert "analitica" not in line and str(user_id) not in line, line
    assert b"2 files" in checked.stderr
