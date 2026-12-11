
from collections.abc import Generator

import pytest
from sqlalchemy import make_url
from sqlalchemy.orm import Session

from transettle.core.config import get_settings
from transettle.db.engine import engine


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """Provide an isolated database session with automatic rollback."""
    settings = get_settings()
    database_url = make_url(settings.database_url)

    if settings.app_env != "development":
        pytest.fail("Integration tests are restricted to the development environment.")

    if (
        database_url.get_backend_name() != "postgresql"
        or database_url.database != "transettle"
    ):
        pytest.fail(
            "Integration tests are restricted to the PostgreSQL 'transettle' database."
        )

    with engine.connect() as connection:
        transaction = connection.begin()

        session = Session(
            bind=connection,
            autoflush=False,
            autocommit=False,
            join_transaction_mode="create_savepoint",
        )

        try:
            yield session
        finally:
            session.close()
            transaction.rollback()