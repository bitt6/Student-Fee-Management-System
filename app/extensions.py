"""Shared Flask extensions."""
import ipaddress
import os

from flask import request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()


def client_ip_for_rate_limit():
    """Use Railway Edge's client IP header, with a safe socket fallback.

    The public Railway Edge overwrites X-Real-IP before forwarding requests.
    This app has no TCP proxy and no untrusted peer services in its environment;
    do not expose an untrusted internal caller to this listener.
    """
    forwarded_ip = request.headers.get("X-Real-IP", "").strip()
    if forwarded_ip:
        try:
            return str(ipaddress.ip_address(forwarded_ip))
        except ValueError:
            pass
    return get_remote_address()


limiter = Limiter(
    key_func=client_ip_for_rate_limit,
    default_limits=[],
    storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
)
