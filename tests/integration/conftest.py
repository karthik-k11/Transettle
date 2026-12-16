
from collections.abc import Generator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, make_url
from sqlalchemy.orm import Session

from transettle.core.config import get_settings
from transettle.db.engine import SessionLocal, engine
from transettle.db.enums import EventProcessingStatus, PaymentEventType, PaymentStatus
from transettle.db.models import Payment, PaymentEvent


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


@pytest.fixture
def committed_payment(db_session: Session) -> Generator[UUID, None, None]:
    with SessionLocal() as session:
        payment = Payment(
            amount_paise=12500,
            currency="INR",
            payer_id=f"payer-{uuid4().hex[:12]}",
            payee_id=f"payee-{uuid4().hex[:12]}",
            status=PaymentStatus.INITIATED,
        )
        session.add(payment)
        session.flush()
        payment_id = payment.payment_id
        session.add(
            PaymentEvent(
                payment_id=payment_id,
                event_type=PaymentEventType.PAYMENT_INITIATED,
                event_timestamp=datetime.now(UTC),
                source="integration_setup",
                idempotency_key=f"setup:{payment_id}",
                payload={},
                processing_status=EventProcessingStatus.APPLIED,
            )
        )
        session.commit()

    try:
        yield payment_id
    finally:
        with SessionLocal.begin() as session:
            session.execute(
                delete(PaymentEvent).where(PaymentEvent.payment_id == payment_id)
            )
            session.execute(delete(Payment).where(Payment.payment_id == payment_id))