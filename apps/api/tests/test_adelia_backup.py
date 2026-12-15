"""scripts/adelia_backup.py: the offsite backup to a private GitHub repo (2026-11-24).

Standard library on the server, so these tests talk to a fake GitHub served from
this process, never to the real one. What they hold the script to:

- a backup that failed half way leaves nothing published,
- an old backup goes, the newest never does, and other releases are never touched,
- a backup's age is the stamp in its own tag, never GitHub's `created_at`,
- the token never follows a download to the signed storage URL,
- what is downloaded is decrypted only after it matches its checksums, and what is
  decrypted matches the manifest it was sealed with.

The round trip through age needs the `age` binary and skips without it. CI installs
it (.github/workflows/ci.yml, 2026-12-15), and a test below holds it to that.
"""
from __future__ import annotations

import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "adelia_backup", REPO_ROOT / "scripts" / "adelia_backup.py")
backup = importlib.util.module_from_spec(_spec)
sys.modules["adelia_backup"] = backup
_spec.loader.exec_module(backup)

sys.path.insert(0, str(REPO_ROOT / "apps" / "api" / "scripts"))
import blob_archive  # noqa: E402

REPO = "madre/backups"
TOKEN = "fake-token-for-tests"
needs_age = pytest.mark.skipif(shutil.which("age") is None, reason="needs the age binary")


# What GitHub sends as a release's `created_at`: the date of the commit its tag points
# to, here the README the repository was born with, the same for every backup.
COMMIT_DATE = "2026-01-05T09:00:00Z"


def _tag(when: datetime, prefix: str = "backup-") -> str:
    return f"{prefix}{when.strftime('%Y%m%d-%H%M%S')}"


class FakeGitHub:
    """The release endpoints the script calls, in memory. Pages of PAGE releases so
    pagination is exercised with a handful. `created_at` behaves as on GitHub (the
    tagged commit's date, see COMMIT_DATE) and `published_at` is set on publishing."""

    PAGE = 2

    def __init__(self) -> None:
        self.releases: list[dict] = []
        self.blobs: dict[int, bytes] = {}
        self.redirect_auth: list[str | None] = []
        self.fail_upload_named: str | None = None
        self.next_id = 1
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()

    def _id(self) -> int:
        self.next_id += 1
        return self.next_id

    def add_release(self, tag: str, draft: bool = False, body: str = "") -> dict:
        rid = self._id()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        release = {
            "id": rid, "tag_name": tag, "draft": draft, "assets": [], "body": body,
            "created_at": COMMIT_DATE, "published_at": None if draft else now,
            "upload_url": f"{self.base}/uploads/repos/{REPO}/releases/{rid}/assets{{?name,label}}",
        }
        self.releases.append(release)
        return release

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # quiet
                pass

            def _send(self, status, payload=None, headers=None):
                raw = b"" if payload is None else json.dumps(payload).encode()
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authorized(self) -> bool:
                return self.headers.get("Authorization") == f"Bearer {TOKEN}"

            def do_GET(self):
                url = urlsplit(self.path)
                if url.path.startswith("/blob/"):
                    fake.redirect_auth.append(self.headers.get("Authorization"))
                    data = fake.blobs[int(url.path.rsplit("/", 1)[1])]
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if not self._authorized():
                    return self._send(401)
                if url.path == f"/repos/{REPO}/releases":
                    page = int(parse_qs(url.query).get("page", ["1"])[0])
                    items = fake.releases[(page - 1) * fake.PAGE: page * fake.PAGE]
                    link = {}
                    if page * fake.PAGE < len(fake.releases):
                        link = {"Link": f'<{fake.base}/repos/{REPO}/releases?per_page=100'
                                        f'&page={page + 1}>; rel="next"'}
                    return self._send(200, items, link)
                m = re.fullmatch(rf"/repos/{REPO}/releases/(\d+)/assets", url.path)
                if m:
                    rel = next(r for r in fake.releases if r["id"] == int(m.group(1)))
                    return self._send(200, rel["assets"])
                m = re.fullmatch(rf"/repos/{REPO}/releases/assets/(\d+)", url.path)
                if m:
                    return self._send(302, None, {"Location": f"{fake.base}/blob/{m.group(1)}"})
                return self._send(404)

            def do_POST(self):
                if not self._authorized():
                    return self._send(401)
                url = urlsplit(self.path)
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if url.path == f"/repos/{REPO}/releases":
                    data = json.loads(body)
                    rel = fake.add_release(data["tag_name"], draft=data.get("draft", False),
                                           body=data.get("body", ""))
                    return self._send(201, rel)
                m = re.fullmatch(rf"/uploads/repos/{REPO}/releases/(\d+)/assets", url.path)
                if m:
                    name = parse_qs(url.query)["name"][0]
                    if name == fake.fail_upload_named:
                        return self._send(502)
                    rel = next(r for r in fake.releases if r["id"] == int(m.group(1)))
                    aid = fake._id()
                    fake.blobs[aid] = body
                    asset = {"id": aid, "name": name, "size": len(body), "state": "uploaded",
                             "url": f"{fake.base}/repos/{REPO}/releases/assets/{aid}"}
                    rel["assets"].append(asset)
                    return self._send(201, asset)
                return self._send(404)

            def do_PATCH(self):
                m = re.fullmatch(rf"/repos/{REPO}/releases/(\d+)", urlsplit(self.path).path)
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                rel = next(r for r in fake.releases if r["id"] == int(m.group(1)))
                rel["draft"] = body["draft"]
                if not body["draft"]:
                    rel["published_at"] = datetime.now(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ")
                return self._send(200, rel)

            def do_DELETE(self):
                path = urlsplit(self.path).path
                m = re.fullmatch(rf"/repos/{REPO}/releases/(\d+)", path)
                if m:
                    fake.releases = [r for r in fake.releases if r["id"] != int(m.group(1))]
                return self._send(204)

        return Handler


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch):
    """The operator's own settings (a shell where a drill just ran) must not leak in."""
    import os

    for name in list(os.environ):
        if name.startswith("ADELIA_BACKUP_") or name in ("GITHUB_TOKEN", "GH_TOKEN"):
            monkeypatch.delenv(name)


@pytest.fixture
def github():
    fake = FakeGitHub()
    yield fake
    fake.close()


def _client(fake: FakeGitHub) -> "backup.GitHub":
    return backup.GitHub(REPO, TOKEN, api=fake.base, timeout=10)


def test_the_token_never_follows_a_download_to_storage(github, tmp_path):
    client = _client(github)
    draft = client.create_draft("backup-1", "t", "n")
    part = tmp_path / "adelia.tar.age"
    part.write_bytes(b"ciphertext" * 1000)

    asset = client.upload(draft, part)
    client.download(asset, tmp_path / "back")

    assert (tmp_path / "back").read_bytes() == part.read_bytes()
    assert github.redirect_auth == [None]


def test_every_page_of_releases_is_read(github):
    for i in range(5):
        github.add_release(f"backup-{i}")

    assert [r["tag_name"] for r in _client(github).releases()] == [
        f"backup-{i}" for i in range(5)]


def test_old_backups_go_the_newest_never_and_nothing_else_is_touched():
    now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)

    def rel(name, days, draft=False, tag=None):
        return {"id": name, "name": name, "draft": draft, "created_at": COMMIT_DATE,
                "tag_name": tag or _tag(now - timedelta(days=days))}

    releases = [rel("old", 40), rel("recent", 3), rel("edge", 29.9),
                rel("v1.0", 400, tag="v1.0"), rel("manual", 400, tag="backup-manual"),
                rel("killed-run", 1, draft=True), rel("running", 0.01, draft=True)]
    expired = {r["name"] for r in backup.select_expired(releases, "backup-", 30, now)}
    assert expired == {"old", "killed-run"}

    # A month without backups must not end with none: the newest stays, however old.
    alone = [rel("last", 90), rel("older", 120)]
    assert [r["name"] for r in backup.select_expired(alone, "backup-", 30, now)] == ["older"]


def test_a_backups_age_is_its_own_stamp_not_githubs_created_at():
    """Live run of 2026-11-24: a backup published at 22:38:04Z came back from GitHub
    with created_at 21:51:52Z, the date of the README commit its tag points to. Every
    backup shares that date, so reading it would keep one backup at random once the
    repository is 30 days old and call the newest stale every day after the first."""
    now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
    releases = [{"id": days, "draft": False, "created_at": COMMIT_DATE,
                 "tag_name": _tag(now - timedelta(days=days))} for days in (40, 1, 2)]

    assert [r["id"] for r in backup.select_expired(releases, "backup-", 30, now)] == [40]
    assert backup.newest(releases, "backup-")["id"] == 1
    assert backup.backup_time(releases[1], "backup-") == now - timedelta(days=1)
    assert backup.backup_time({"tag_name": "backup-manual"}, "backup-") is None


def test_a_file_is_split_under_the_limit_and_comes_back_whole(tmp_path):
    whole = bytes(range(256)) * 41
    sealed = tmp_path / "x.tar.age"
    sealed.write_bytes(whole)

    parts = backup.split_file(sealed, part_bytes=4096)

    assert [p.name for p in parts] == [f"x.tar.age.{i:03d}" for i in range(3)]
    assert all(p.stat().st_size <= 4096 for p in parts)
    assert b"".join(p.read_bytes() for p in parts) == whole


# ---------------------------------------------------------------- full round trip


def _blobs_tar(path: Path, files: dict[str, bytes], missing: int = 0) -> None:
    import hashlib

    with tarfile.open(path, mode="w", format=tarfile.PAX_FORMAT) as tar:
        listed = []
        for key, data in files.items():
            digest = hashlib.sha256(data).hexdigest()
            tar.addfile(blob_archive._member(blob_archive.OBJECTS + key, data, {
                blob_archive.PAX_SHA256: digest, blob_archive.PAX_TYPE: "application/pdf"}),
                io.BytesIO(data))
            listed.append({"key": key, "bytes": len(data), "sha256": digest})
        absent = [{"key": f"users/1/lost-{i}.pdf", "document_id": str(i)}
                  for i in range(missing)]
        raw = json.dumps({"format": 1, "files": listed, "missing": absent}).encode()
        tar.addfile(blob_archive._member(blob_archive.MANIFEST, raw), io.BytesIO(raw))


@pytest.fixture
def configured(github, tmp_path, monkeypatch):
    identity = tmp_path / "identity.txt"
    if shutil.which("age-keygen"):
        subprocess.run(["age-keygen", "-o", str(identity)], check=True, capture_output=True)
        public = subprocess.run(["age-keygen", "-y", str(identity)], check=True,
                                capture_output=True, text=True).stdout.strip()
        monkeypatch.setenv("ADELIA_BACKUP_RECIPIENT", public)
    monkeypatch.setenv("ADELIA_BACKUP_REPO", REPO)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.setenv("ADELIA_BACKUP_GITHUB_API", github.base)
    monkeypatch.setenv("ADELIA_BACKUP_WORKDIR", str(tmp_path / "work"))
    return identity


DB = b"PGDMP" + bytes(range(256)) * 64
FILES = {"users/1/a-analitica.pdf": b"%PDF-1.4 uno", "users/1/b-cartilla.pdf": b"%PDF-1.4 dos"}


def _fake_dump(container, database, out):
    out.write_bytes(DB)


def _fake_blobs(cmd, out):
    _blobs_tar(out, FILES)
    return backup.verify_blobs(out)


@needs_age
def test_a_backup_comes_back_exactly_as_it_was_sealed(github, configured, tmp_path):
    tag = backup.run_backup(dump=_fake_dump, blobs=_fake_blobs, part_bytes=1500)

    published = [r for r in github.releases if not r["draft"]]
    assert [r["tag_name"] for r in published] == [tag]
    names = [a["name"] for a in published[0]["assets"]]
    assert names[-1] == "SHA256SUMS" and len(names) > 2  # split in parts
    # Ciphertext only: nothing of the dump or the files is readable on GitHub. Whole
    # stretches of the clear text, not b"PDF": three given bytes turn up by chance
    # in 30 KB of ciphertext about once in 500 runs. Every file, not the first one.
    for asset in published[0]["assets"]:
        blob = github.blobs[asset["id"]]
        assert DB[:32] not in blob
        assert not any(clear in blob for clear in FILES.values())
    # What a human, or `check`, reads without the key: how many originals it holds.
    assert "Originales: 2; ausentes en el almacenamiento: 0." in published[0]["body"]

    manifest = backup.fetch(_client(github), "backup-", None, tmp_path / "out", configured)

    assert manifest["tag"] == tag
    assert (tmp_path / "out" / "db.dump").read_bytes() == DB
    assert manifest["blobs"]["files"] == 2
    with tarfile.open(tmp_path / "out" / "blobs.tar") as tar:
        assert tar.extractfile("objects/users/1/a-analitica.pdf").read() == b"%PDF-1.4 uno"
    # The whole database in clear on the operator's disk: hers alone to read.
    for name in backup.BUNDLE:
        assert (tmp_path / "out" / name).stat().st_mode & 0o077 == 0, name


@needs_age
def test_a_changed_byte_on_github_is_caught_before_decrypting(github, configured, tmp_path):
    backup.run_backup(dump=_fake_dump, blobs=_fake_blobs)
    asset = next(a for a in github.releases[0]["assets"] if a["name"] != "SHA256SUMS")
    tampered = bytearray(github.blobs[asset["id"]])
    tampered[100] ^= 0x01
    github.blobs[asset["id"]] = bytes(tampered)

    with pytest.raises(backup.BackupError, match="no coincide con SHA256SUMS"):
        backup.fetch(_client(github), "backup-", None, tmp_path / "out", configured)
    assert not (tmp_path / "out" / "db.dump").exists()


@needs_age
def test_a_failed_upload_leaves_nothing_published(github, configured, monkeypatch):
    github.fail_upload_named = "SHA256SUMS"
    monkeypatch.setattr(backup.time, "sleep", lambda s: None)

    with pytest.raises(backup.BackupError):
        backup.run_backup(dump=_fake_dump, blobs=_fake_blobs)

    assert github.releases == []


@needs_age
def test_a_dump_that_is_not_a_dump_stops_the_backup(github, configured):
    def broken(container, database, out):
        out.write_bytes(b"")
        raise backup.BackupError("pg_dump falló (1): connection refused")

    with pytest.raises(backup.BackupError, match="pg_dump"):
        backup.run_backup(dump=broken, blobs=_fake_blobs)
    assert github.releases == []


def test_check_says_when_the_newest_backup_is_too_old(github, configured, capsys):
    github.add_release(_tag(datetime.now(timezone.utc) - timedelta(hours=40)))
    assert backup.main(["check", "--max-age-hours", "30"]) == backup.FAILED
    assert "40 h" in capsys.readouterr().out

    github.add_release(_tag(datetime.now(timezone.utc) - timedelta(hours=2)))
    assert backup.main(["check", "--max-age-hours", "30"]) == 0
    assert "hace 2 h" in capsys.readouterr().out


def test_ci_installs_age_before_the_tests_and_lints_last():
    """The four round-trip tests above were green on the laptop and skipped in CI,
    where nobody reads the count of skips. Text and not YAML: PyYAML is nobody's
    declared dependency here. Lint stays last, or a style error hides the tests."""
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    api_job = ci[ci.index("\n  api:\n"):ci.index("\n  web:\n")]
    steps = re.findall(r"^      - name: (.+)$", api_job, flags=re.MULTILINE)

    install = next(i for i, name in enumerate(steps) if name.startswith("Install age"))
    assert re.search(r"apt-get install [^\n]*\bage\b", api_job)
    assert install < steps.index("Tests")
    assert steps[-1] == "Lint (ruff)"


def test_missing_configuration_is_its_own_exit_code(monkeypatch, capsys):
    monkeypatch.delenv("ADELIA_BACKUP_REPO", raising=False)
    monkeypatch.setenv("ADELIA_BACKUP_RECIPIENT", "age1example")
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)

    assert backup.main(["backup"]) == backup.CONFIG
    err = capsys.readouterr().err
    assert "ADELIA_BACKUP_REPO" in err and TOKEN not in err


# ------------------------------------------- review of 2026-12-14 (PR #84)
#
# None of these needs the `age` binary: they stop before anything is sealed, or
# never seal. So they run on any machine, also where the round trip above skips.


@pytest.fixture
def keyless(configured, monkeypatch):
    """`configured`, with a recipient even where age is not installed."""
    monkeypatch.setenv("ADELIA_BACKUP_RECIPIENT", "age1onlyfortestsneverusedtoencrypt")
    return configured


def _no_blobs(missing: int):
    def export(cmd, out):
        _blobs_tar(out, {}, missing=missing)
        return backup.verify_blobs(out)
    return export


def test_an_export_with_no_file_in_it_is_not_a_backup(github, keyless, tmp_path):
    """An empty bucket (the MinIO volume recreated, S3_BUCKET changed, a restore
    whose import was skipped) made every key "missing", which is listed and not
    fatal: the run published a backup with no original in it, logged "archivos 0"
    to a journal nobody reads, exited 0 and pruned one good backup. Thirty nights
    later no backup held a single file, and the monitor had been green throughout."""
    now = datetime.now(timezone.utc)
    github.add_release(_tag(now - timedelta(days=40)))
    github.add_release(_tag(now - timedelta(days=1)))
    before = [r["tag_name"] for r in github.releases]

    with pytest.raises(backup.BackupError, match="ningún archivo.*3") as refused:
        backup.run_backup(dump=_fake_dump, blobs=_no_blobs(missing=3))

    assert "users/" not in str(refused.value)  # counts, never keys
    assert [r["tag_name"] for r in github.releases] == before  # nothing published, nothing pruned
    work = tmp_path / "work"
    assert not (work / "last-success").exists()
    assert [p for p in work.iterdir() if p.is_dir()] == []


def test_a_database_with_no_originals_yet_is_still_backed_up(github, keyless, monkeypatch):
    """The refusal is for files the database cites and storage does not return. A
    new install with no upload yet has neither."""
    def sealed(files, recipients, out):
        out.write_bytes(b"age-encryption.org/v1 (fake ciphertext)")

    monkeypatch.setattr(backup, "encrypt", sealed)

    tag = backup.run_backup(dump=_fake_dump, blobs=_no_blobs(missing=0))

    (release,) = github.releases
    assert release["tag_name"] == tag and release["draft"] is False
    assert "Originales: 0; ausentes en el almacenamiento: 0." in release["body"]


def test_check_says_how_many_originals_the_newest_backup_holds(github, keyless, capsys):
    """And fails when any of them was not in storage (decided 2026-12-15): it used
    to print the same count after "ok:" with code 0, and the monitor said nothing."""
    note = "Copia cifrada (age) de AdelIA. Originales: 41; ausentes en el almacenamiento: {}."
    github.add_release(_tag(datetime.now(timezone.utc) - timedelta(hours=3)), body=note.format(0))
    assert backup.main(["check"]) == 0
    said = capsys.readouterr().out
    assert said.startswith("ok:")
    assert "41 originales, 0 ausentes en el almacenamiento" in said

    github.add_release(_tag(datetime.now(timezone.utc) - timedelta(hours=2)), body=note.format(3))
    assert backup.main(["check"]) == backup.LOST
    said = capsys.readouterr().out
    assert said.startswith("faltan originales:")
    assert "41 originales, 3 ausentes en el almacenamiento" in said

    # Too old comes first: with the backups stopped, its count says nothing of today.
    assert backup.main(["check", "--max-age-hours", "1"]) == backup.FAILED
    assert "2 h" in capsys.readouterr().out


def test_check_refuses_a_backup_stamped_in_the_future(github, keyless, capsys):
    """A server clock 45 days ahead for one night leaves a backup whose age is
    negative for 45 days: `check` said "ok" all that time, with backups stopped."""
    github.add_release(_tag(datetime.now(timezone.utc) - timedelta(hours=3)))
    github.add_release(_tag(datetime.now(timezone.utc) + timedelta(days=45)))

    assert backup.main(["check", "--max-age-hours", "30"]) == backup.FAILED
    assert "futuro" in capsys.readouterr().out

    # A draft from that night blocks the pruning just the same: it is said too.
    github.releases[-1]["draft"] = True
    assert backup.main(["check", "--max-age-hours", "30"]) == backup.FAILED
    assert "futuro" in capsys.readouterr().out

    # A few minutes between two clocks is not the future.
    github.releases.pop()
    github.add_release(_tag(datetime.now(timezone.utc) + timedelta(minutes=5)))
    assert backup.main(["check", "--max-age-hours", "30"]) == 0
    assert "hace 0 h" in capsys.readouterr().out


def test_nothing_is_pruned_while_a_backup_is_stamped_in_the_future():
    """The ages below are measured against a clock that one of the two machines has
    wrong. Deleting on that evidence is how 29 of 29 backups went in the probe."""
    now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)

    def rel(name, when, draft=False):
        return {"id": name, "name": name, "draft": draft, "tag_name": _tag(when)}

    releases = [rel("ahead", now + timedelta(days=45)), rel("old", now - timedelta(days=40)),
                rel("recent", now - timedelta(days=3)),
                rel("killed-run", now - timedelta(days=1), draft=True)]
    assert backup.select_expired(releases, "backup-", 30, now) == []

    on_time = [r for r in releases if r["name"] != "ahead"]
    assert {r["name"] for r in backup.select_expired(on_time, "backup-", 30, now)} == {
        "old", "killed-run"}


def _sealed(files, recipients, out):
    out.write_bytes(b"age-encryption.org/v1 (fake ciphertext)")


@pytest.fixture
def month_of_backups(github, keyless, monkeypatch):
    """29 nights on GitHub, whose API answers with the real date, and a run that
    needs neither docker nor age."""
    monkeypatch.setattr(backup, "encrypt", _sealed)
    now = datetime.now(timezone.utc)
    tags = [_tag(now - timedelta(days=days)) for days in range(29, 0, -1)]
    for tag in tags:
        github.add_release(tag)
    return tags


@pytest.mark.parametrize("days", [45, -45])
def test_a_server_with_the_wrong_date_deletes_nothing_that_very_night(
        github, month_of_backups, monkeypatch, capsys, days):
    """The night itself: the server 45 days ahead stamps its backup with its own
    clock and measured the others, and the future, with the same one. Nothing looked
    ahead of it and 29 of 29 went. GitHub's clock is the second opinion."""
    monkeypatch.setattr(
        backup, "_now", lambda: datetime.now(timezone.utc) + timedelta(days=days))

    tag = backup.run_backup(dump=_fake_dump, blobs=_fake_blobs)

    assert [r["tag_name"] for r in github.releases] == [*month_of_backups, tag]
    assert "el de GitHub" in capsys.readouterr().err

    # The next night with the clock right: the odd stamp, if it is ahead, still stops
    # the pruning, and if it is behind it is simply the oldest.
    monkeypatch.setattr(backup, "_now", lambda: datetime.now(timezone.utc))
    backup.prune(_client(github), "backup-", 30)
    assert {r["tag_name"] for r in github.releases} >= set(month_of_backups)


def test_a_run_deletes_a_few_backups_at_most_the_oldest_first(
        github, month_of_backups, monkeypatch, capsys):
    """Whatever else goes wrong with a date, one run must not take the history."""
    monkeypatch.setenv("ADELIA_BACKUP_KEEP_DAYS", "10")

    tag = backup.run_backup(dump=_fake_dump, blobs=_fake_blobs)

    left = [r["tag_name"] for r in github.releases]
    assert left == [*month_of_backups[backup.MAX_DELETIONS:], tag]
    said = capsys.readouterr()
    assert f"{backup.MAX_DELETIONS} copia(s) caducada(s) borrada(s)" in said.out
    assert "quedan" in said.err


def test_without_githubs_time_nothing_is_pruned(github, month_of_backups, monkeypatch, capsys):
    monkeypatch.setattr(backup, "_http_date", lambda value: None)

    assert backup.prune(_client(github), "backup-", 1) == 0
    assert [r["tag_name"] for r in github.releases] == month_of_backups
    assert "no dijo la hora" in capsys.readouterr().err


@pytest.mark.parametrize("value", [None, "", "ayer"])
def test_a_date_header_that_cannot_be_read_is_no_date(value):
    assert backup._http_date(value) is None
    assert backup._http_date("Tue, 15 Dec 2026 03:10:00 GMT") == datetime(
        2026, 12, 15, 3, 10, tzinfo=timezone.utc)


@pytest.mark.parametrize("days", ["0", "-3", "treinta"])
def test_keep_days_below_one_is_refused(github, keyless, monkeypatch, capsys, days):
    """0 or a negative number deletes every backup but the newest on the next run."""
    github.add_release(_tag(datetime.now(timezone.utc) - timedelta(days=2)))
    monkeypatch.setenv("ADELIA_BACKUP_KEEP_DAYS", days)
    # `main` runs the real steps: stand-ins, so that no regression of this check
    # ever reaches docker from a test.
    monkeypatch.setitem(backup.run_backup.__kwdefaults__, "dump", _fake_dump)
    monkeypatch.setitem(backup.run_backup.__kwdefaults__, "blobs", _fake_blobs)

    assert backup.main(["backup"]) == backup.CONFIG
    assert "ADELIA_BACKUP_KEEP_DAYS" in capsys.readouterr().err
    assert len(github.releases) == 1


def _pg_writes(data: bytes, returncode: int = 0, stderr: bytes = b""):
    def fake(container, command, *, stdin=None, stdout=None, timeout=3600):
        stdout.write(data)
        return subprocess.CompletedProcess([], returncode, b"", stderr)
    return fake


def test_what_pg_dump_wrote_must_be_a_dump(monkeypatch, tmp_path):
    """`dump_database` itself, which no test ran: the one above it hands run_backup a
    stand-in that raises by its own hand. A pg_dump that exits 0 with an error page
    on stdout, or dies half way, must stop the backup before it is sealed."""
    monkeypatch.setattr(backup, "_pg", _pg_writes(b"not a dump"))
    with pytest.raises(backup.BackupError, match="no escribió un volcado"):
        backup.dump_database("c", None, tmp_path / "db.dump")

    monkeypatch.setattr(backup, "_pg", _pg_writes(b"PGDMP half", 1, b"FATAL: terminating\n"))
    with pytest.raises(backup.BackupError, match=r"pg_dump falló \(1\): FATAL"):
        backup.dump_database("c", None, tmp_path / "db.dump")

    monkeypatch.setattr(backup, "_pg", _pg_writes(DB))
    backup.dump_database("c", None, tmp_path / "db.dump")
    assert (tmp_path / "db.dump").read_bytes() == DB


def _dump_that_fails(container, database, out):
    out.write_bytes(DB)
    raise backup.BackupError("pg_dump falló (1): connection refused")


def test_what_a_killed_run_left_is_removed_before_the_next_backup(github, keyless, tmp_path):
    """SIGKILL, a power cut: no handler runs. The scratch directory stayed under
    /var/tmp, which survives reboots, with the whole database in clear, outside the
    14 and 30 day retentions and outside account erasure, and no later run looked."""
    work = tmp_path / "work"
    left = work / "20261101-033000-abcd1234"
    left.mkdir(parents=True)
    (left / "db.dump").write_bytes(DB)
    (work / "last-success").write_text("backup-20261031-033000\n")
    # A work directory pointed at a shared place: only a run's own scratch goes.
    (work / "otra-cosa").mkdir()

    with pytest.raises(backup.BackupError, match="pg_dump"):
        backup.run_backup(dump=_dump_that_fails, blobs=_fake_blobs)

    assert not left.exists()
    assert list(work.rglob("db.dump")) == []
    assert (work / "last-success").read_text() == "backup-20261031-033000\n"
    assert (work / "otra-cosa").is_dir()


def test_a_second_backup_does_not_start_while_one_runs(github, keyless, tmp_path):
    """Removing every scratch directory is only safe if none belongs to a live run."""
    import fcntl

    work = tmp_path / "work"
    running = work / "20261214-033000-live"
    running.mkdir(parents=True)
    with (work / "lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(backup.BackupError, match="otra copia"):
            backup.run_backup(dump=_fake_dump, blobs=_fake_blobs)
        assert running.exists()
    assert github.releases == []


HARNESS = """
import importlib.util, sys, time

spec = importlib.util.spec_from_file_location("adelia_backup", sys.argv[1])
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)

def stuck(container, database, out):
    out.write_bytes(b"PGDMP the whole database, in clear")
    print("dumping", flush=True)
    time.sleep(120)

backup.run_backup.__kwdefaults__["dump"] = stuck
sys.exit(backup.main(["backup"]))
"""


@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_a_stopped_backup_leaves_no_clear_dump_on_disk(tmp_path, name):
    """`systemctl stop`, a reboot or the unit's 6 h timeout send SIGTERM; a closed
    terminal sends SIGHUP. Python dies on both where it stands, `finally` does not
    run, and the dump stayed in clear in the work directory for good."""
    import os
    import signal

    harness = tmp_path / "harness.py"
    harness.write_text(HARNESS)
    work = tmp_path / "work"
    env = {
        "PATH": os.environ.get("PATH", ""),
        "ADELIA_BACKUP_REPO": REPO, "GITHUB_TOKEN": TOKEN,
        "ADELIA_BACKUP_RECIPIENT": "age1onlyfortestsneverusedtoencrypt",
        "ADELIA_BACKUP_WORKDIR": str(work),
        # Never reached: the run is stopped before anything is uploaded.
        "ADELIA_BACKUP_GITHUB_API": "http://127.0.0.1:9",
    }
    proc = subprocess.Popen(
        [sys.executable, str(harness), str(REPO_ROOT / "scripts" / "adelia_backup.py")],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "dumping", proc.stderr.read()
        assert len(list(work.rglob("db.dump"))) == 1  # the clear dump is on disk now
        proc.send_signal(getattr(signal, name))
        code = proc.wait(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
        proc.stderr.close()

    assert code == 128 + getattr(signal, name)
    assert list(work.rglob("db.dump")) == []
    assert [p for p in work.iterdir() if p.is_dir()] == []
