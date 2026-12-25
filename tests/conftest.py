import asyncio
import os

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql://ndr:ndr@localhost:5433/ndr_test")
os.environ.update(
    APP_SECRET="test-secret-test-secret", OPS_PASSWORD="test-password", SECURE_COOKIES="false",
    EVAL_HOOKS_ENABLED="true", POLLER_ENABLED="false", LLM_API_KEY="", GROQ_API_KEY="", TMS_API_KEY="",
)

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import db  # noqa: E402
from app.models import Base  # noqa: E402
from tests.harness import ensure_database  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    from alembic import command
    from alembic.config import Config

    asyncio.run(ensure_database(os.environ["DATABASE_URL"]))
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
async def clean_db(_schema):
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with db.engine().begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
async def stack(clean_db):
    from app import clock
    from app.runtime import runtime
    from tests.harness import Stack

    st = Stack()
    yield st
    clock.set_clock(None)
    runtime.http = runtime.llm = runtime.backoff = None
