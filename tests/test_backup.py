"""Backup tests. Real rclone, with its "local" backend standing in for Drive."""
import fcntl
import hashlib
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backup import core

requires_rclone = pytest.mark.skipif(not shutil.which("rclone"), reason="rclone not installed")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    database = tmp_path / "data" / "fee_tracker.db"
    database.parent.mkdir()
    connection = sqlite3.connect(database)
    connection.executescript(
        "CREATE TABLE admin_users(id INTEGER PRIMARY KEY);"
        "CREATE TABLE students(id INTEGER PRIMARY KEY, full_name TEXT);"
        "CREATE TABLE fee_records(id INTEGER PRIMARY KEY);"
        "CREATE TABLE alembic_version(version_num TEXT);"
        "INSERT INTO students VALUES (1, 'Test Student');"
    )
    connection.close()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", "ab" * 32)
    monkeypatch.setenv("RCLONE_CONFIG_GDRIVE_TYPE", "local")
    monkeypatch.setenv("BACKUP_REMOTE", f"gdrive:{tmp_path / 'drive'}")
    monkeypatch.delenv("RCLONE_BIN", raising=False)
    return tmp_path, database


def fake_rclone(tmp_path, monkeypatch, body):
    script = tmp_path / "fake-rclone"
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)
    monkeypatch.setenv("RCLONE_BIN", str(script))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@requires_rclone
def test_backup_is_encrypted_and_restores_into_an_empty_project(env):
    tmp_path, database = env
    before = digest(database)
    name = core.run_backup()
    stored = (tmp_path / "drive" / name).read_bytes()
    assert stored.startswith(core.MAGIC)
    assert b"Test Student" not in stored and b"SQLite format" not in stored
    assert digest(database) == before
    target = core.restore(target=tmp_path / "new-project" / "fee_tracker.db")
    rows = sqlite3.connect(target).execute("SELECT full_name FROM students").fetchall()
    assert rows == [("Test Student",)]
    assert core.read_status()["last_file"] == name


@requires_rclone
def test_restore_protects_existing_data(env):
    _, database = env
    core.run_backup()
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE students SET full_name='Changed'")
    with pytest.raises(core.BackupError, match="--replace"):
        core.restore()
    core.restore(replace=True)
    query = "SELECT full_name FROM students"
    assert sqlite3.connect(database).execute(query).fetchone() == ("Test Student",)
    safety = next(core.state_dir().glob("pre-restore-*.db"))
    assert sqlite3.connect(safety).execute(query).fetchone() == ("Changed",)


@requires_rclone
def test_wrong_key_and_tampering_are_rejected(env, monkeypatch):
    tmp_path, _ = env
    name = core.run_backup()
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", "cd" * 32)
    with pytest.raises(core.BackupError, match="decrypt"):
        core.restore(target=tmp_path / "out.db")
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", "ab" * 32)
    stored = tmp_path / "drive" / name
    data = bytearray(stored.read_bytes())
    data[-1] ^= 1
    stored.write_bytes(data)
    with pytest.raises(core.BackupError, match="decrypt"):
        core.restore(target=tmp_path / "out.db")
    assert not (tmp_path / "out.db").exists()


def test_empty_database_is_not_uploaded(env):
    tmp_path, database = env
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM students")
    assert core.run_backup() is None
    assert not (tmp_path / "drive").exists()


def test_overlapping_jobs_are_refused(env):
    with open(core.state_dir() / "backup.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        with pytest.raises(core.AlreadyRunning):
            core.run_backup()


def test_upload_failures_are_retried_and_logged(env, monkeypatch):
    tmp_path, _ = env
    monkeypatch.setenv("RCLONE_CONFIG_GDRIVE_TOKEN", "super-secret-token")
    fake_rclone(tmp_path, monkeypatch, 'echo "denied super-secret-token" >&2; exit 1')
    waits = []
    with pytest.raises(core.BackupError):
        core.run_backup(sleep=waits.append)
    assert waits == list(core.RETRY_DELAYS)
    status = core.read_status()
    assert "denied [redacted]" in status["last_error"]
    assert "super-secret-token" not in status["last_error"]


def test_corrupted_upload_is_detected(env, monkeypatch):
    tmp_path, _ = env
    # "Downloads" (remote to local) return different bytes from what was uploaded.
    fake_rclone(tmp_path, monkeypatch, 'case "$2" in gdrive:*) echo junk > "$3";; esac')
    with pytest.raises(core.BackupError, match="checksum"):
        core.run_backup(sleep=lambda _: None)
    assert "last_success" not in core.read_status()


@requires_rclone
def test_only_thirty_backups_are_kept(env):
    tmp_path, _ = env
    drive = tmp_path / "drive"
    drive.mkdir()
    start = datetime.now(timezone.utc) - timedelta(days=40)
    for day in range(35):
        (drive / f"fee-backup-{start + timedelta(days=day):%Y%m%dT%H%M%SZ}.db.enc").touch()
    (drive / "my-notes.txt").touch()
    newest = core.run_backup()
    names = core.list_backups()
    assert len(names) == core.KEEP_BACKUPS and names[0] == newest
    assert (drive / "my-notes.txt").exists()


def test_due_every_ten_days_at_two_am_ist(env):
    first_slot = datetime(2027, 1, 1, 20, 30, tzinfo=timezone.utc)  # 02:00 IST on Jan 2
    assert core.latest_slot(first_slot) == first_slot
    assert core.latest_slot(first_slot - timedelta(seconds=1)) == first_slot - timedelta(days=1)
    core.write_status(last_success=(first_slot + timedelta(minutes=5)).isoformat())
    next_slot = first_slot + timedelta(days=10)
    assert not core.is_due(next_slot - timedelta(seconds=1))
    assert core.is_due(next_slot)


def test_fresh_project_skips_without_retrying(env):
    _, database = env
    database.unlink()
    assert core.run_backup(sleep=pytest.fail) is None
    assert not database.exists()


def test_missing_database_after_a_success_is_a_failure(env):
    _, database = env
    core.write_status(last_success=datetime.now(timezone.utc).isoformat())
    database.unlink()
    with pytest.raises(core.BackupError, match="missing"):
        core.run_backup(sleep=lambda _: None)
