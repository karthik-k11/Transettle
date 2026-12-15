
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from transettle.db.enums import PaymentEventType, PaymentStatus
from transettle.db.models import Payment, PaymentEvent


def create_payment(
    db_session: Session,
    *,
    amount_paise: int = 12500,
    currency: str = "INR",
) -> Payment:
    payment = Payment(
        amount_paise=amount_paise,
        currency=currency,
        payer_id=f"payer-{uuid.uuid4().hex[:12]}",
        payee_id=f"payee-{uuid.uuid4().hex[:12]}",
        status=PaymentStatus.INITIATED,
    )
    db_session.add(payment)
    db_session.flush()
    return payment


def test_payment_insert_and_retrieve(db_session: Session) -> None:
    payment = create_payment(db_session)

    retrieved = db_session.scalar(
        select(Payment).where(Payment.payment_id == payment.payment_id)
    )

    assert retrieved is not None
    assert retrieved.amount_paise == 12500
    assert retrieved.currency == "INR"
    assert retrieved.status == PaymentStatus.INITIATED


def test_payment_event_insert_and_retrieve(db_session: Session) -> None:
    payment = create_payment(db_session)

    event = PaymentEvent(
        payment_id=payment.payment_id,
        event_type=PaymentEventType.PAYMENT_INITIATED,
        event_timestamp=datetime.now(UTC),
        source="integration_test",
        idempotency_key=f"test-{uuid.uuid4()}",
        payload={"test": True},
    )
    db_session.add(event)
    db_session.flush()

    retrieved = db_session.scalar(
        select(PaymentEvent).where(PaymentEvent.event_id == event.event_id)
    )

    assert retrieved is not None
    assert retrieved.payment_id == payment.payment_id
    assert retrieved.event_type == PaymentEventType.PAYMENT_INITIATED
    assert retrieved.payload == {"test": True}


def test_payment_event_rejects_unknown_payment(db_session: Session) -> None:
    event = PaymentEvent(
        payment_id=uuid.uuid4(),
        event_type=PaymentEventType.PAYMENT_INITIATED,
        event_timestamp=datetime.now(UTC),
        source="integration_test",
        idempotency_key=f"unknown-{uuid.uuid4()}",
        payload={},
    )
    db_session.add(event)

    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()


def test_payment_rejects_non_positive_amount(db_session: Session) -> None:
    payment = Payment(
        amount_paise=0,
        currency="INR",
        payer_id=f"payer-{uuid.uuid4().hex[:12]}",
        payee_id=f"payee-{uuid.uuid4().hex[:12]}",
        status=PaymentStatus.INITIATED,
    )
    db_session.add(payment)

    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()


def test_payment_rejects_invalid_currency_length(db_session: Session) -> None:
    payment = Payment(
        amount_paise=1000,
        currency="INDIA",
        payer_id=f"payer-{uuid.uuid4().hex[:12]}",
        payee_id=f"payee-{uuid.uuid4().hex[:12]}",
        status=PaymentStatus.INITIATED,
    )
    db_session.add(payment)

    with pytest.raises(DataError):
        db_session.flush()

    db_session.rollback()


def test_payment_event_rejects_duplicate_idempotency_key(
    db_session: Session,
) -> None:
    payment = create_payment(db_session)
    idempotency_key = f"duplicate-{uuid.uuid4()}"

    first_event = PaymentEvent(
        payment_id=payment.payment_id,
        event_type=PaymentEventType.PAYMENT_INITIATED,
        event_timestamp=datetime.now(UTC),
        source="integration_test",
        idempotency_key=idempotency_key,
        payload={},
    )
    db_session.add(first_event)
    db_session.flush()

    second_event = PaymentEvent(
        payment_id=payment.payment_id,
        event_type=PaymentEventType.PAYMENT_PENDING,
        event_timestamp=datetime.now(UTC),
        source="integration_test",
        idempotency_key=idempotency_key,
        payload={},
    )
    db_session.add(second_event)

    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()