import asyncio
import sys

from alembic import context
from sqlalchemy.exc import DBAPIError

from app.config import get_settings
from app.db import connection_help, make_engine
from app.models import Base


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    url = get_settings().database_url
    engine = make_engine(url, 1)
    try:
        # Check the connection first, so a migration error is never reported as a connection error.
        async with engine.connect():
            pass
    except (OSError, DBAPIError) as exc:
        sys.exit(connection_help(url, exc))
    async with engine.connect() as conn:
        await conn.run_sync(run)
        await conn.commit()
    await engine.dispose()


asyncio.run(main())
