
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy import func, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session
from starlette.responses import Response

from transettle.api.routes.payments import create_payment as create_payment_endpoint
from transettle.api.schemas import PaymentCreate, PaymentEventRead, PaymentRead
from transettle.db.engine import SessionLocal
from transettle.db.enums import EventProcessingStatus, PaymentEventType, PaymentStatus
from transettle.db.models import Payment, PaymentEvent
from transettle.services.payment_lifecycle import ingest_payment_event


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


def test_payment_creation_persists_initial_event_atomically(
    db_session: Session,
) -> None:
    payment = create_payment_endpoint(
        PaymentCreate(
            amount_paise=12500,
            payer_id="payer-initial",
            payee_id="payee-initial",
        ),
        Response(),
        db_session,
    )

    events = db_session.scalars(
        select(PaymentEvent).where(PaymentEvent.payment_id == payment.payment_id)
    ).all()

    assert payment.status == PaymentStatus.INITIATED
    assert len(events) == 1
    assert events[0].event_type == PaymentEventType.PAYMENT_INITIATED
    assert events[0].processing_status == EventProcessingStatus.APPLIED
    assert events[0].idempotency_key == f"payment-created:{payment.payment_id}"
    event_response = PaymentEventRead.model_validate(events[0])
    payment_response = PaymentRead.model_validate(payment)
    assert event_response.event_timestamp.utcoffset() == timedelta(0)
    assert event_response.received_at.utcoffset() == timedelta(0)
    assert payment_response.created_at.utcoffset() == timedelta(0)


def test_event_insert_failure_rolls_back_payment_state_update(
    db_session: Session,
) -> None:
    payment = create_payment_endpoint(
        PaymentCreate(
            amount_paise=12500,
            payer_id="payer-rollback",
            payee_id="payee-rollback",
        ),
        Response(),
        db_session,
    )
    idempotency_key = f"rollback-{uuid.uuid4()}"
    event_timestamp = datetime.now(UTC)

    def violate_event_foreign_key(session, _flush_context, _instances) -> None:
        for candidate in session.new:
            if (
                isinstance(candidate, PaymentEvent)
                and candidate.idempotency_key == idempotency_key
            ):
                candidate.payment_id = uuid.uuid4()

    sqlalchemy_event.listen(db_session, "before_flush", violate_event_foreign_key)
    try:
        with pytest.raises(IntegrityError):
            ingest_payment_event(
                db_session,
                payment_id=payment.payment_id,
                event_type=PaymentEventType.PAYMENT_PENDING,
                event_timestamp=event_timestamp,
                source="integration_test",
                idempotency_key=idempotency_key,
                payload={},
            )
    finally:
        sqlalchemy_event.remove(
            db_session,
            "before_flush",
            violate_event_foreign_key,
        )

    persisted_payment = db_session.get(Payment, payment.payment_id)
    persisted_event_count = db_session.scalar(
        select(func.count())
        .select_from(PaymentEvent)
        .where(PaymentEvent.idempotency_key == idempotency_key)
    )

    assert persisted_payment is not None
    assert persisted_payment.status == PaymentStatus.INITIATED
    assert persisted_event_count == 0


def test_concurrent_same_key_requests_create_one_event(committed_payment) -> None:
    payment_id = committed_payment
    idempotency_key = f"concurrent-{uuid.uuid4()}"
    event_timestamp = datetime.now(UTC)
    start = Barrier(2)

    def ingest():
        with SessionLocal() as session:
            start.wait(timeout=10)
            result = ingest_payment_event(
                session,
                payment_id=payment_id,
                event_type=PaymentEventType.PAYMENT_PENDING,
                event_timestamp=event_timestamp,
                source="integration_test",
                idempotency_key=idempotency_key,
                payload={"concurrent": True},
            )
            return result.event.event_id, result.inserted

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: ingest(), range(2)))

    with SessionLocal() as session:
        payment = session.get(Payment, payment_id)
        events = session.scalars(
            select(PaymentEvent).where(
                PaymentEvent.idempotency_key == idempotency_key
            )
        ).all()

    assert sum(inserted for _, inserted in results) == 1
    assert results[0][0] == results[1][0]
    assert len(events) == 1
    assert events[0].processing_status == EventProcessingStatus.APPLIED
    assert payment is not None
    assert payment.status == PaymentStatus.PENDING


def test_concurrent_different_events_serialize_payment_updates(
    committed_payment,
) -> None:
    payment_id = committed_payment
    pending_timestamp = datetime.now(UTC) + timedelta(seconds=5)
    success_timestamp = pending_timestamp + timedelta(seconds=1)
    start = Barrier(2)

    def ingest(event_type, event_timestamp, idempotency_key):
        with SessionLocal() as session:
            start.wait(timeout=10)
            result = ingest_payment_event(
                session,
                payment_id=payment_id,
                event_type=event_type,
                event_timestamp=event_timestamp,
                source="integration_test",
                idempotency_key=idempotency_key,
                payload={},
            )
            return result.event.event_type, result.event.processing_status

    requests = [
        (
            PaymentEventType.PAYMENT_PENDING,
            pending_timestamp,
            f"pending-{uuid.uuid4()}",
        ),
        (
            PaymentEventType.PAYMENT_SUCCEEDED,
            success_timestamp,
            f"success-{uuid.uuid4()}",
        ),
    ]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda args: ingest(*args), requests))

    with SessionLocal() as session:
        payment = session.get(Payment, payment_id)
        events = session.scalars(
            select(PaymentEvent).where(
                PaymentEvent.payment_id == payment_id,
                PaymentEvent.event_type.in_(
                    [
                        PaymentEventType.PAYMENT_PENDING,
                        PaymentEventType.PAYMENT_SUCCEEDED,
                    ]
                ),
            )
        ).all()

    processing_by_type = {event_type: processing for event_type, processing in results}
    assert payment is not None
    assert payment.status == PaymentStatus.SUCCESS
    assert (
        processing_by_type[PaymentEventType.PAYMENT_SUCCEEDED]
        == EventProcessingStatus.APPLIED
    )
    assert processing_by_type[PaymentEventType.PAYMENT_PENDING] in {
        EventProcessingStatus.APPLIED,
        EventProcessingStatus.DEFERRED,
    }
    assert len(events) == 2