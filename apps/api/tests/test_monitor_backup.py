"""scripts/monitor-adelia.sh: what the Mac's monitor says about the backups (2026-12-15).

The script runs for real, with a PATH where `python3` answers what `adelia_backup.py
check` would and `curl` always fails, so nothing leaves the machine: no site is probed
and no Telegram message is sent. With no credentials the script prints each message to
stderr, and that is what these tests read.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "monitor-adelia.sh"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

FRESH = (0, "ok: backup-1, hace 3 h; 41 originales, 0 ausentes en el almacenamiento")
OLD = (1, "la última copia (backup-1) tiene 40 h")
BLIND = (2, "no se pudo comprobar: sin red")


def _lost(n: int) -> tuple[int, str]:
    return 3, (f"faltan originales: backup-1, hace 3 h; 41 originales, {n} ausentes"
               " en el almacenamiento")


@pytest.fixture
def monitor(tmp_path):
    fakes = tmp_path / "bin"
    fakes.mkdir()
    answer, code = tmp_path / "answer", tmp_path / "code"
    for name, body in (("python3", f'cat "{answer}"; exit "$(cat "{code}")"'), ("curl", "exit 7")):
        fake = fakes / name
        fake.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        fake.chmod(0o755)
    env = {"PATH": f"{fakes}:/usr/bin:/bin", "HOME": str(tmp_path),
           "XDG_STATE_HOME": str(tmp_path / "state"), "ADELIA_BACKUP_REPO": "madre/backups",
           "GODI_TELEGRAM_ENV": str(tmp_path / "none"), "ADELIA_BASE_URL": "http://127.0.0.1:9"}

    def an_hour(check: tuple[int, str]) -> list[str]:
        """One hourly check with this answer, and what was said about the backups."""
        code.write_text(str(check[0]), encoding="utf-8")
        answer.write_text(check[1], encoding="utf-8")
        (tmp_path / "state" / "adelia-monitor" / "backup_checked").unlink(missing_ok=True)
        done = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True,
                              timeout=30)
        return [line for line in done.stderr.splitlines() if "caída" not in line]

    return an_hour


def test_lost_originals_are_said_and_not_only_counted(monitor):
    assert monitor(FRESH) == []

    [said] = monitor(_lost(2))
    assert "ha perdido archivos de las familias" in said and "2 ausentes" in said
    assert monitor(_lost(2)) == []  # said once, not every hour
    [said] = monitor(_lost(5))  # more of them is news
    assert "5 ausentes" in said

    [said] = monitor(FRESH)
    assert "Ya no falta ningún original" in said
    assert monitor(FRESH) == []


def test_a_file_lost_for_good_does_not_hide_the_day_the_backups_stop(monitor):
    """Both under one "alerted" and the second would have been silent."""
    assert len(monitor(_lost(1))) == 1
    [said] = monitor(OLD)
    assert "40 h" in said
    assert monitor(OLD) == []

    # They come back, with the same file still gone: the recovery is said, the
    # loss is not repeated.
    [said] = monitor(_lost(1))
    assert "al día" in said


def test_not_being_able_to_ask_changes_neither_and_is_said_the_sixth_time(monitor):
    assert len(monitor(_lost(1))) == 1
    assert [len(monitor(BLIND)) for _ in range(6)] == [0, 0, 0, 0, 0, 1]
    assert monitor(_lost(1)) == []
