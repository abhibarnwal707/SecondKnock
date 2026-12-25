import logging
import sys

import pytest

from app.config import async_database_url
from app.logging import RedactingFormatter


def test_supabase_pooler_url_uses_ssl():
    url, ssl = async_database_url("postgresql://postgres.abc:p%40ss@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres")
    assert url.drivername == "postgresql+asyncpg" and url.password == "p@ss" and url.port == 5432 and ssl


def test_sslmode_is_translated_and_local_is_plain():
    url, ssl = async_database_url("postgres://u:p@host.example/db?sslmode=require")
    assert ssl and not url.query
    assert async_database_url("postgresql://u:p@localhost/db")[1] is False


def test_other_databases_are_refused():
    with pytest.raises(ValueError):
        async_database_url("mysql://u:p@h/db")


def test_log_lines_and_tracebacks_are_redacted():
    try:
        raise RuntimeError("customer 9876543210 at 560038")
    except RuntimeError:
        info = sys.exc_info()
    record = logging.LogRecord("x", 20, "f", 1, "call +91 98765 43210 pin %s key Bearer abc123", ("560 038",), info)
    out = RedactingFormatter().format(record)
    for secret in ("98765", "43210", "560 038", "560038", "abc123"):
        assert secret not in out
