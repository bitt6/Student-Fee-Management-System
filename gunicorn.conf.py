"""Loaded automatically by gunicorn from the project root.

The backup scheduler runs beside the web server because a Railway volume can be
attached to only one service, so a separate service could not read the database.
"""
import os
import subprocess
import sys


def when_ready(server):
    if os.getenv("BACKUP_ENABLED", "").lower() in {"1", "true", "yes"}:
        server.backup_process = subprocess.Popen([sys.executable, "-m", "backup", "schedule"])


def on_exit(server):
    process = getattr(server, "backup_process", None)
    if process and process.poll() is None:
        process.terminate()
