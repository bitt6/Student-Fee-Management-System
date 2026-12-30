"""Snapshot, encrypt, upload, verify, prune and restore the SQLite database.

Everything is configured through environment variables; nothing secret is stored
in the repository or written to logs.
"""
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parent.parent
IST = timezone(timedelta(hours=5, minutes=30))  # India has no daylight saving.
BACKUP_HOUR_IST = 2
BACKUP_INTERVAL_DAYS = 10
KEEP_BACKUPS = 30
RETRY_DELAYS = (30, 120, 300)  # seconds between the four attempts
MAGIC = b"SFMSBK1\n"
NAME_RE = re.compile(r"^fee-backup-(\d{8}T\d{6}Z)\.db\.enc$")
REQUIRED_TABLES = {"admin_users", "students", "fee_records", "alembic_version"}

log = logging.getLogger("backup")


class BackupError(Exception):
    """A problem worth showing to the operator."""


class ConfigError(BackupError):
    """Missing or invalid settings; retrying cannot fix these."""


class AlreadyRunning(BackupError):
    pass


def database_path() -> Path:
    """Resolve DATABASE_URL the same way Flask-SQLAlchemy does for this app."""
    url = os.getenv("DATABASE_URL", "sqlite:///fee_tracker.db").strip()
    if not url.startswith("sqlite:///"):
        raise ConfigError("Backups support a file-based SQLite DATABASE_URL only.")
    path = Path(url[len("sqlite:///"):].split("?")[0])
    return path if path.is_absolute() else ROOT / "instance" / path


def state_dir() -> Path:
    """Lock, log and status live next to the database, so on the same volume."""
    path = database_path().parent / "backups"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def setup_logging() -> None:
    if log.handlers:
        return
    formatter = logging.Formatter("%(asctime)s [backup] %(levelname)s %(message)s")
    handlers = [logging.StreamHandler(sys.stdout)]
    try:
        handlers.append(RotatingFileHandler(state_dir() / "backup.log", maxBytes=500_000, backupCount=3))
    except (OSError, ConfigError):
        pass  # Still log to stdout (Railway deploy logs).
    for handler in handlers:
        handler.setFormatter(formatter)
        log.addHandler(handler)
    log.setLevel(logging.INFO)


def read_status() -> dict:
    try:
        return json.loads((state_dir() / "status.json").read_text())
    except (OSError, ValueError):
        return {}


def write_status(**changes) -> None:
    status = {**read_status(), **changes}
    temporary = state_dir() / "status.json.tmp"
    temporary.write_text(json.dumps(status, indent=2))
    temporary.replace(state_dir() / "status.json")


@contextmanager
def exclusive_lock():
    """One backup or restore at a time, across processes."""
    with open(state_dir() / "backup.lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise AlreadyRunning("Another backup or restore is already running.") from None
        yield  # Closing the file releases the lock, even if the process dies.


def encryption_key() -> bytes:
    value = os.getenv("BACKUP_ENCRYPTION_KEY", "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise ConfigError("BACKUP_ENCRYPTION_KEY must be 64 hexadecimal characters.")
    return bytes.fromhex(value)


def encrypt(data: bytes, key: bytes) -> bytes:
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, key: bytes) -> bytes:
    if not blob.startswith(MAGIC):
        raise BackupError("Not a backup file made by this system.")
    nonce, body = blob[len(MAGIC):len(MAGIC) + 12], blob[len(MAGIC) + 12:]
    try:
        return AESGCM(key).decrypt(nonce, body, MAGIC)
    except (InvalidTag, ValueError):
        raise BackupError("Cannot decrypt: wrong BACKUP_ENCRYPTION_KEY or damaged file.") from None


def check_integrity(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        result = [row[0] for row in connection.execute("PRAGMA integrity_check")]
        if result != ["ok"]:
            raise BackupError(f"SQLite integrity check failed: {result[:3]}")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError("SQLite foreign key check failed.")
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = REQUIRED_TABLES - tables
        if missing:
            raise BackupError(f"Database is missing tables: {', '.join(sorted(missing))}")
    except sqlite3.DatabaseError as error:
        raise BackupError(f"Not a readable SQLite database: {error}") from None
    finally:
        connection.close()


def has_data(path: Path) -> bool:
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return any(
            connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            for table in ("admin_users", "students", "fee_records") if table in tables
        )
    finally:
        connection.close()


def is_uninitialised(path: Path) -> bool:
    """True before the first `flask db upgrade`: no file, or a file with no tables."""
    if not path.is_file() or path.stat().st_size == 0:
        return True
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return connection.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone() is None
    finally:
        connection.close()


def copy_database(source: Path, destination: Path) -> None:
    """SQLite online backup: consistent even while the app is writing."""
    reader = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    writer = sqlite3.connect(destination, timeout=30)
    try:
        reader.backup(writer)
    finally:
        writer.close()
        reader.close()


def remote_path(name: str = "") -> str:
    remote = os.getenv("BACKUP_REMOTE", "gdrive:Student-Fee-Backups-Automatic").rstrip("/")
    return f"{remote}/{name}" if name else remote


def redact(text: str) -> str:
    for variable, value in os.environ.items():
        secret = variable == "BACKUP_ENCRYPTION_KEY" or (
            variable.startswith("RCLONE_CONFIG_") and variable.endswith(("TOKEN", "SECRET"))
        )
        if secret and value:
            text = text.replace(value, "[redacted]")
    return re.sub(r'("(?:access|refresh)_token"\s*:\s*")[^"]+', r"\1[redacted]", text)


def rclone(*args: str) -> str:
    binary = shutil.which(os.getenv("RCLONE_BIN", "rclone"))
    if not binary:
        raise ConfigError("rclone is not installed.")
    with tempfile.TemporaryDirectory() as scratch:
        # Remotes come from RCLONE_CONFIG_* variables; this file only absorbs token refreshes.
        environment = {**os.environ, "RCLONE_CONFIG": str(Path(scratch) / "rclone.conf")}
        try:
            result = subprocess.run(
                [binary, *args, "--retries", "3", "--contimeout", "30s", "--timeout", "120s"],
                env=environment, capture_output=True, text=True, timeout=600,
            )
        except subprocess.TimeoutExpired:
            raise BackupError(f"rclone {args[0]} timed out.") from None
    if result.returncode:
        raise BackupError(f"rclone {args[0]} failed: {redact(result.stderr.strip())[-800:]}")
    return result.stdout


def list_backups() -> list:
    """Backup file names on the remote, newest first."""
    names = rclone("lsf", "--files-only", remote_path()).splitlines()
    return sorted((name for name in names if NAME_RE.match(name)), reverse=True)


def ist_day(name: str):
    stamp = datetime.strptime(NAME_RE.match(name).group(1), "%Y%m%dT%H%M%SZ")
    return stamp.replace(tzinfo=timezone.utc).astimezone(IST).date()


def expired(names: list) -> list:
    """Keep the newest 30 backup dates; return older files."""
    keep = {}
    for name in sorted(names, reverse=True):
        day = ist_day(name)
        if day not in keep and len(keep) < KEEP_BACKUPS:
            keep[day] = name
    return [name for name in names if name not in keep.values()]


def prune(just_uploaded: str) -> None:
    for name in expired(list_backups()):
        if name != just_uploaded:
            rclone("deletefile", remote_path(name))
            log.info("Removed old backup %s", name)


def backup_once(key: bytes):
    """One attempt. Returns the uploaded file name, or None if there is no data yet."""
    source = database_path()
    if is_uninitialised(source):
        if read_status().get("last_success"):
            raise BackupError(f"The database at {source} is missing or empty.")
        return None  # fresh project: nothing to protect yet, and don't hold the lock
    with tempfile.TemporaryDirectory() as scratch:  # private (0700) and always removed
        scratch = Path(scratch)
        snapshot = scratch / "snapshot.db"
        copy_database(source, snapshot)
        check_integrity(snapshot)
        if not has_data(snapshot):
            # Never let a fresh or wiped database push real backups out of rotation.
            return None
        plain = snapshot.read_bytes()
        sealed = encrypt(plain, key)
        if decrypt(sealed, key) != plain:
            raise BackupError("Encrypted backup did not decrypt to the snapshot.")
        name = f"fee-backup-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.db.enc"
        local = scratch / name
        local.write_bytes(sealed)
        rclone("copyto", str(local), remote_path(name))
        downloaded = scratch / "downloaded.enc"
        rclone("copyto", remote_path(name), str(downloaded))
        if hashlib.sha256(downloaded.read_bytes()).digest() != hashlib.sha256(sealed).digest():
            raise BackupError("Uploaded file does not match what was sent (checksum mismatch).")
        log.info("Uploaded and verified %s (%d bytes)", name, len(sealed))
        return name


def run_backup(sleep=time.sleep):
    """Locked backup with retries. Returns the file name, or None if skipped."""
    setup_logging()
    with exclusive_lock():
        key = encryption_key()
        started = datetime.now(timezone.utc).isoformat()
        attempts = len(RETRY_DELAYS) + 1
        for attempt in range(1, attempts + 1):
            try:
                name = backup_once(key)
                break
            except Exception as error:
                message = redact(f"{type(error).__name__}: {error}")
                log.error("Attempt %d/%d failed: %s", attempt, attempts, message)
                if attempt == attempts or isinstance(error, ConfigError):
                    write_status(last_failure=started, last_error=message)
                    log.error("BACKUP FAILED. The original database was not changed.")
                    raise
                sleep(RETRY_DELAYS[attempt - 1])
        if name is None:
            log.warning("Skipped: there is no admin, student or fee data to back up yet.")
            return None
        write_status(last_success=started, last_file=name, last_error=None)
        try:
            prune(name)
        except BackupError as error:
            log.warning("Backup succeeded, but removing old backups failed: %s", error)
        return name


def restore(name: str = "latest", target: Path = None, replace: bool = False) -> Path:
    """Restore a backup into the database. The previous database is kept as a copy."""
    setup_logging()
    target = Path(target) if target else database_path()
    with exclusive_lock():
        key = encryption_key()
        if name == "latest":
            names = list_backups()
            if not names:
                raise BackupError(f"No backups found in {remote_path()}.")
            name = names[0]
        if not NAME_RE.match(name):
            raise BackupError(f"Not a backup file name: {name}")
        occupied = target.is_file() and target.stat().st_size > 0 and has_data(target)
        if occupied and not replace:
            raise BackupError(f"{target} already contains data. Add --replace to overwrite it.")
        with tempfile.TemporaryDirectory() as scratch:
            sealed = Path(scratch) / name
            rclone("copyto", remote_path(name), str(sealed))
            restored = Path(scratch) / "restored.db"
            restored.write_bytes(decrypt(sealed.read_bytes(), key))
            check_integrity(restored)
            target.parent.mkdir(parents=True, exist_ok=True)
            if occupied:
                safety = state_dir() / f"pre-restore-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.db"
                copy_database(target, safety)
                log.info("Saved the previous database to %s", safety)
            # Copying through SQLite respects its locks, so no file is swapped under the app.
            copy_database(restored, target)
            check_integrity(target)
        log.info("Restored %s into %s", name, target)
        return target


def latest_slot(now: datetime) -> datetime:
    """The most recent 2:00 AM IST at or before `now`."""
    local = now.astimezone(IST)
    slot = local.replace(hour=BACKUP_HOUR_IST, minute=0, second=0, microsecond=0)
    return slot if slot <= local else slot - timedelta(days=1)


def is_due(now: datetime) -> bool:
    """Run at the 2:00 AM IST slot once 10 days have elapsed since last success."""
    last = read_status().get("last_success")
    if not last:
        return True  # first backup: catch up at the next scheduler check
    try:
        last_success = datetime.fromisoformat(last)
    except (TypeError, ValueError):
        return True  # recover safely from a malformed status file
    if last_success.tzinfo is None:
        last_success = last_success.replace(tzinfo=timezone.utc)
    return latest_slot(now) >= latest_slot(last_success) + timedelta(days=BACKUP_INTERVAL_DAYS)


def schedule() -> None:
    """Run every 10 days at 2:00 AM IST, catching up after sleep or restarts."""
    setup_logging()
    parent = os.getppid()
    retry_after = 0.0
    log.info("Scheduler started: every %d days at %02d:00 IST.", BACKUP_INTERVAL_DAYS, BACKUP_HOUR_IST)
    mount = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
    if os.getenv("RAILWAY_ENVIRONMENT") and not (mount and database_path().is_relative_to(mount)):
        log.warning("The database is NOT on a volume and will be lost on redeploy.")
    while os.getppid() == parent:  # stop when gunicorn goes away
        try:
            if time.monotonic() >= retry_after and is_due(datetime.now(timezone.utc)):
                retry_after = time.monotonic() + 3600  # after a skip or failure
                run_backup()
        except AlreadyRunning:
            retry_after = time.monotonic() + 300
        except Exception as error:  # the scheduler must survive any failure
            log.error("Will retry in one hour: %s", redact(str(error)))
        time.sleep(30)
