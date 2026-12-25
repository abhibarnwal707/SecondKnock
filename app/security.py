"""Separate keys for each purpose, all derived from APP_SECRET."""
from __future__ import annotations

import base64
import hashlib
import hmac
import time

from cryptography.fernet import Fernet

from app.config import get_settings


def _key(purpose: str) -> bytes:
    return hmac.new(get_settings().app_secret.encode(), purpose.encode(), hashlib.sha256).digest()


def phone_hash(phone: str) -> str:
    """Keyed, because a plain hash of a 10-digit number can be reversed by trying them all."""
    digits = "".join(c for c in phone if c.isdigit())[-10:]
    return hmac.new(_key("phone"), digits.encode(), hashlib.sha256).hexdigest()


def key_hash(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()


def encrypt(value: str) -> str:
    return Fernet(base64.urlsafe_b64encode(_key("tms-key"))).encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return Fernet(base64.urlsafe_b64encode(_key("tms-key"))).decrypt(value.encode()).decode()


def sign_session(operator: str, hours: int = 12) -> str:
    body = f"{base64.urlsafe_b64encode(operator.encode()).decode()}.{int(time.time()) + hours * 3600}"
    return body + "." + hmac.new(_key("session"), body.encode(), hashlib.sha256).hexdigest()


def read_session(cookie: str | None) -> str | None:
    try:
        body, sig = (cookie or "").rsplit(".", 1)
        name, expires = body.split(".")
        good = hmac.compare_digest(sig, hmac.new(_key("session"), body.encode(), hashlib.sha256).hexdigest())
        return base64.urlsafe_b64decode(name).decode() if good and int(expires) > time.time() else None
    except ValueError:
        return None
