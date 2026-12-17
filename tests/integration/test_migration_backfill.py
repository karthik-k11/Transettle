import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from transettle.db.engine import engine


def test_processing_disposition_migration_backfills_historical_rows(db_session):
    migration_path = (
        Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / "3e542594912b_add_payment_event_processing_disposition.py"
    )
    spec = importlib.util.spec_from_file_location(
        "payment_event_processing_migration",
        migration_path,
    )
    assert spec is not None
    assert spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(
                text("CREATE TEMPORARY TABLE payment_events (event_id UUID PRIMARY KEY)")
            )
            connection.execute(
                text(
                    "INSERT INTO payment_events (event_id) VALUES (:first), (:second)"
                ),
                {"first": str(uuid4()), "second": str(uuid4())},
            )

            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()

            historical_rows = connection.execute(
                text(
                    """
                    SELECT processing_status, processing_reason
                    FROM payment_events
                    """
                )
            ).all()
            assert len(historical_rows) == 2
            assert all(row.processing_status == "deferred" for row in historical_rows)
            assert all(
                row.processing_reason
                == "Pre-lifecycle event requires reconciliation"
                for row in historical_rows
            )

            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            """
                            INSERT INTO payment_events (event_id, processing_status)
                            VALUES (:event_id, 'invalid')
                            """
                        ),
                        {"event_id": str(uuid4())},
                    )

            with Operations.context(MigrationContext.configure(connection)):
                with pytest.raises(RuntimeError, match="intentionally irreversible"):
                    migration.downgrade()
        finally:
            transaction.rollback()
