"""Settings, read from environment variables only.

The app never opens a .env file by itself. For local use run
`uv run --env-file .env ...`, so tests cannot pick up a real key by accident.
"""
from __future__ import annotations

import re
import sys
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

ROOT = Path(__file__).resolve().parent.parent
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "db", "postgres"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", env_ignore_empty=True)

    database_url: str
    database_pool_size: int = 5
    app_secret: str = Field(min_length=16)
    ops_password: str = Field(min_length=6)

    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str = ""
    webhook_secret: str = ""
    poll_interval_seconds: int = 300
    poller_enabled: bool = True

    eval_hooks_enabled: bool = False
    eval_deadline_seconds: float = 25

    outreach_enabled: bool = False
    outreach_per_minute: int = 10
    outreach_max_age_minutes: int = 0  # 0 = no limit; otherwise the older backlog is left for the desk
    reminder_after_minutes: float = 60
    handoff_after_minutes: float = 60
    outbox_max_attempts: int = 12

    first_check_enabled: bool = False
    final_check_enabled: bool = False

    llm_provider: str = "groq"
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    llm_fallback_model: str = "openai/gpt-oss-20b"
    llm_api_key: str = Field("", validation_alias=AliasChoices("LLM_API_KEY", "GROQ_API_KEY"))
    llm_daily_cap: int = 80  # per model; Groq's published table lists 100 a day
    llm_per_minute_cap: int = 8  # per model; the table lists 10 a minute
    llm_timeout_seconds: float = 6

    ops_contact: str = "care@example.com"
    message_rate_inr: float = 0.115
    message_tax_rate: float = 0.18
    usd_inr: float = 90.0  # [ASSUME] used only to show LLM list price in rupees
    demo_enabled: bool = True
    open_desk: bool = False  # no sign-in: only for a demo with sandbox data
    secure_cookies: bool = True


def async_database_url(raw: str) -> tuple[URL, bool]:
    """Turn a host's postgresql:// URL into the asyncpg form. Returns (url, needs_ssl)."""
    url = make_url(raw.strip())
    if url.get_backend_name() not in ("postgresql", "postgres"):
        raise ValueError("DATABASE_URL must be a postgresql:// URL")
    if not re.fullmatch(r"[A-Za-z0-9._:-]*", url.host or ""):
        # An unescaped "@" in the password puts part of the password into the host.
        raise ValueError("DATABASE_URL has an invalid host")
    query = dict(url.query)
    sslmode = str(query.pop("sslmode", query.pop("ssl", "")))
    for unsupported in ("channel_binding", "pgbouncer", "supa"):
        query.pop(unsupported, None)
    needs_ssl = sslmode != "disable" and (bool(sslmode) or (url.host or "") not in LOCAL_HOSTS)
    return url.set(drivername="postgresql+asyncpg", query=query), needs_ssl


@lru_cache
def get_settings() -> Settings:
    try:
        settings = Settings()  # type: ignore[call-arg]
        async_database_url(settings.database_url)
        return settings
    except ValidationError as exc:
        # Print names and reasons only. The default message would echo secret values.
        lines = [f"  {'.'.join(map(str, e['loc'])).upper()}: {e['msg']}" for e in exc.errors()]
        sys.exit("Configuration error. Set these environment variables:\n" + "\n".join(lines))
    except Exception:
        sys.exit("Configuration error: DATABASE_URL is not a valid postgresql:// URL. "
                 "Special characters in the password must be URL-encoded.")
