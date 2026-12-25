#!/bin/sh
set -e
alembic upgrade head
# One process on purpose: the rate limiter and conversation locks live in memory.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 --proxy-headers --forwarded-allow-ips='*'
