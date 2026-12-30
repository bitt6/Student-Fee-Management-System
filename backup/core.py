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
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parent.parent
IST = timezone(timedelta(hours=5, minutes=30))  # India has no daylight saving.
BACKUP_DEBOUNCE_SECONDS = 3
BACKUP_RETRY_SECONDS = 60
KEEP_BACKUPS = 300
RETRY_DELAYS = (30, 120, 300)  # seconds between the four attempts
MAGIC = b"SFMSBK1\n"
ASSET_MAGIC = b"SFMSAS1\n"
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
                env=environment, capture_output=True, text=True, timeout=3600,
            )
        except subprocess.TimeoutExpired:
            raise BackupError(f"rclone {args[0]} timed out.") from None
    if result.returncode:
        raise BackupError(f"rclone {args[0]} failed: {redact(result.stderr.strip())[-800:]}")
    return result.stdout



def backup_enabled() -> bool:
    return os.getenv("BACKUP_ENABLED", "").lower() in {"1", "true", "yes"}


def request_backup() -> bool:
    """Persist a backup request after a successful application database commit."""
    if not backup_enabled():
        return False
    marker = state_dir() / "pending"
    marker.touch(exist_ok=True)
    os.utime(marker, None)
    return True


def _asset_keys(database: Path) -> list:
    connection = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    try:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if "learning_resources" not in tables:
            return []
        return [
            row[0] for row in connection.execute(
                "SELECT object_key FROM learning_resources ORDER BY object_key"
            ) if row[0]
        ]
    finally:
        connection.close()


def _asset_remote_name(object_key: str) -> str:
    parts = Path(object_key).parts
    if (
        not object_key.startswith("learning/")
        or not parts
        or any(part in {"", ".", ".."} for part in parts)
        or "\\" in object_key
    ):
        raise BackupError("Invalid learning-resource object key.")
    return f"assets/{object_key}.enc"


def _asset_backups_on_drive() -> set:
    rclone("mkdir", remote_path("assets"))
    return set(
        line.strip() for line in
        rclone("lsf", "--recursive", "--files-only", remote_path("assets")).splitlines()
        if line.strip()
    )


def _encrypt_asset_stream(reader, destination: Path, key: bytes) -> None:
    """Encrypt a potentially large R2 object without loading it into memory."""
    nonce = os.urandom(12)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    with destination.open("wb") as writer:
        writer.write(ASSET_MAGIC + nonce)
        while True:
            chunk = reader.read(1024 * 1024)
            if not chunk:
                break
            writer.write(encryptor.update(chunk))
        writer.write(encryptor.finalize())
        writer.write(encryptor.tag)


def _encrypt_asset_file(source: Path, destination: Path, key: bytes) -> None:
    with source.open("rb") as reader:
        _encrypt_asset_stream(reader, destination, key)


def _decrypt_asset_file(source: Path, destination: Path, key: bytes) -> None:
    """Authenticate and decrypt a large learning object to a temporary file."""
    try:
        with source.open("rb") as reader:
            if reader.read(len(ASSET_MAGIC)) != ASSET_MAGIC:
                raise BackupError("Not an encrypted learning-resource backup.")
            nonce = reader.read(12)
            reader.seek(0, os.SEEK_END)
            total = reader.tell()
            header_size = len(ASSET_MAGIC) + 12
            cipher_size = total - header_size - 16
            if len(nonce) != 12 or cipher_size < 0:
                raise BackupError("Encrypted learning-resource backup is truncated.")
            reader.seek(total - 16)
            tag = reader.read(16)
            decryptor = Cipher(
                algorithms.AES(key), modes.GCM(nonce, tag)
            ).decryptor()
            reader.seek(header_size)
            remaining = cipher_size
            with destination.open("wb") as writer:
                while remaining:
                    chunk = reader.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise BackupError("Encrypted learning-resource backup is truncated.")
                    writer.write(decryptor.update(chunk))
                    remaining -= len(chunk)
                writer.write(decryptor.finalize())
    except InvalidTag:
        destination.unlink(missing_ok=True)
        raise BackupError("Cannot decrypt learning resource: wrong key or damaged file.") from None


def _r2_storage():
    try:
        from app.storage import get_r2_bucket, get_r2_client
        return get_r2_client(), get_r2_bucket()
    except Exception as error:
        raise ConfigError(f"Cloudflare R2 is not configured: {error}") from None


def preserve_asset(object_key: str, key: bytes = None, existing: set = None) -> None:
    """Keep an encrypted Drive copy of an R2 object before it can be deleted."""
    key = key or encryption_key()
    remote_name = _asset_remote_name(object_key)
    existing = _asset_backups_on_drive() if existing is None else existing
    if remote_name.removeprefix("assets/") in existing or remote_name in existing:
        return
    client, bucket = _r2_storage()
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        sealed = scratch / "resource.enc"
        try:
            response = client.get_object(Bucket=bucket, Key=object_key)
            body = response["Body"]
            try:
                _encrypt_asset_stream(body, sealed, key)
            finally:
                body.close()
        except Exception as error:
            raise BackupError(f"Could not read learning resource from R2: {error}") from None
        rclone("copyto", str(sealed), remote_path(remote_name))
        log.info("Archived learning resource %s to Google Drive.", object_key)


def sync_assets(database: Path, key: bytes) -> None:
    """Mirror every active learning resource to Drive before declaring a DB backup complete."""
    object_keys = _asset_keys(database)
    if not object_keys:
        return
    existing = _asset_backups_on_drive()
    for object_key in object_keys:
        preserve_asset(object_key, key=key, existing=existing)
        existing.add(_asset_remote_name(object_key).removeprefix("assets/"))


def restore_assets(database: Path, key: bytes) -> None:
    """Restore all R2 learning objects referenced by a database snapshot."""
    object_keys = _asset_keys(database)
    if not object_keys:
        return
    client, bucket = _r2_storage()
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        for object_key in object_keys:
            remote_name = _asset_remote_name(object_key)
            sealed = scratch / "resource.enc"
            plain = scratch / "resource"
            rclone("copyto", remote_path(remote_name), str(sealed))
            _decrypt_asset_file(sealed, plain, key)
            try:
                client.upload_file(str(plain), bucket, object_key)
            except Exception as error:
                raise BackupError(
                    f"Could not restore learning resource {object_key} to R2: {error}"
                ) from None
            sealed.unlink(missing_ok=True)
            plain.unlink(missing_ok=True)
            log.info("Restored learning resource %s to R2.", object_key)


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
        sync_assets(snapshot, key)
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
        write_status(last_success=started, last_file=name, last_error=None, asset_sync_version=1)
        try:
            prune(name)
        except BackupError as error:
            log.warning("Backup succeeded, but removing old backups failed: %s", error)
        return name


def restore(name: str = "latest", target: Path = None, replace: bool = False) -> Path:
    """Restore a backup into the database. The previous database is kept as a copy."""
    setup_logging()
    restore_to_app_database = target is None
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
            if restore_to_app_database:
                # Re-create R2 objects before switching the live database to reference them.
                restore_assets(restored, key)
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


def schedule() -> None:
    """Process durable backup requests created after successful database commits."""
    setup_logging()
    parent = os.getppid()
    retry_after = 0.0
    marker = state_dir() / "pending"
    claimed = state_dir() / "pending.processing"

    # Recover a request claimed by a worker that was killed during a deployment.
    if claimed.exists():
        request_backup()
        claimed.unlink(missing_ok=True)

    # One baseline backup after this version is deployed also mirrors existing R2 files.
    if read_status().get("asset_sync_version") != 1:
        request_backup()

    log.info(
        "Event-driven backup worker started (debounce %d seconds).",
        BACKUP_DEBOUNCE_SECONDS,
    )
    while os.getppid() == parent:
        try:
            if marker.exists() and time.monotonic() >= retry_after:
                age = time.time() - marker.stat().st_mtime
                if age >= BACKUP_DEBOUNCE_SECONDS:
                    # Atomic rename: a concurrent commit creates a new pending file
                    # instead of having its request accidentally removed.
                    try:
                        marker.replace(claimed)
                    except FileNotFoundError:
                        pass
                    else:
                        try:
                            run_backup()
                            retry_after = 0.0
                        except AlreadyRunning:
                            request_backup()
                            retry_after = time.monotonic() + 15
                        except Exception as error:
                            log.error(
                                "Event backup failed; it will be retried: %s",
                                redact(str(error)),
                            )
                            request_backup()
                            retry_after = time.monotonic() + BACKUP_RETRY_SECONDS
                        finally:
                            claimed.unlink(missing_ok=True)
            time.sleep(2)
        except Exception as error:
            log.error("Backup worker loop error; will retry: %s", redact(str(error)))
            retry_after = time.monotonic() + BACKUP_RETRY_SECONDS
            time.sleep(2)
