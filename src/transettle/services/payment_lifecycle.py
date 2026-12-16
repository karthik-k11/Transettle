from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from transettle.db.enums import EventProcessingStatus, PaymentEventType, PaymentStatus
from transettle.db.models import Payment, PaymentEvent

# Assumes initiated may have reached the payment rail and failed may still have
# a debit awaiting return; remove these edges if business semantics differ.
ALLOWED_TRANSITIONS: dict[PaymentStatus, frozenset[PaymentStatus]] = {
    PaymentStatus.INITIATED: frozenset(
        {
            PaymentStatus.PENDING,
            PaymentStatus.SUCCESS,
            PaymentStatus.FAILED,
            PaymentStatus.REVERSED,
        }
    ),
    PaymentStatus.PENDING: frozenset(
        {
            PaymentStatus.SUCCESS,
            PaymentStatus.FAILED,
            PaymentStatus.REVERSED,
        }
    ),
    PaymentStatus.SUCCESS: frozenset(
        {
            PaymentStatus.REVERSED,
            PaymentStatus.REFUNDED,
        }
    ),
    PaymentStatus.FAILED: frozenset({PaymentStatus.REVERSED}),
    PaymentStatus.REVERSED: frozenset(),
    PaymentStatus.REFUNDED: frozenset(),
}

EVENT_TARGET_STATUS: dict[PaymentEventType, PaymentStatus] = {
    PaymentEventType.PAYMENT_INITIATED: PaymentStatus.INITIATED,
    PaymentEventType.PAYMENT_PENDING: PaymentStatus.PENDING,
    PaymentEventType.PAYMENT_SUCCEEDED: PaymentStatus.SUCCESS,
    PaymentEventType.PAYMENT_FAILED: PaymentStatus.FAILED,
    PaymentEventType.PAYMENT_REVERSED: PaymentStatus.REVERSED,
    PaymentEventType.PAYMENT_REFUNDED: PaymentStatus.REFUNDED,
}


@dataclass(frozen=True)
class EventDecision:
    target_status: PaymentStatus
    processing_status: EventProcessingStatus
    processing_reason: str | None = None


@dataclass(frozen=True)
class EventIngestionResult:
    event: PaymentEvent
    inserted: bool


class PaymentNotFoundError(LookupError):
    pass


class IdempotencyConflictError(ValueError):
    pass


def decide_event_transition(
    current_status: PaymentStatus,
    event_type: PaymentEventType,
    event_timestamp: datetime,
    latest_applied_event_timestamp: datetime | None,
) -> EventDecision:
    """Assess one event; timestamps only defer illegal transitions, never authorize one."""
    target_status = EVENT_TARGET_STATUS[event_type]

    if target_status == current_status:
        return EventDecision(
            target_status=target_status,
            processing_status=EventProcessingStatus.NO_OP,
        )

    if target_status in ALLOWED_TRANSITIONS[current_status]:
        return EventDecision(
            target_status=target_status,
            processing_status=EventProcessingStatus.APPLIED,
        )

    if (
        latest_applied_event_timestamp is not None
        and event_timestamp < latest_applied_event_timestamp
    ):
        return EventDecision(
            target_status=target_status,
            processing_status=EventProcessingStatus.DEFERRED,
            processing_reason=(
                "Event timestamp predates the latest applied event; "
                "transition requires reconciliation."
            ),
        )

    return EventDecision(
        target_status=target_status,
        processing_status=EventProcessingStatus.REJECTED,
        processing_reason=(
            f"Transition from {current_status.value} to {target_status.value} "
            "is not allowed."
        ),
    )


def _event_matches_request(
    event: PaymentEvent,
    *,
    payment_id: UUID,
    event_type: PaymentEventType,
    event_timestamp: datetime,
    source: str,
    payload: Mapping[str, object],
) -> bool:
    return (
        event.payment_id == payment_id
        and event.event_type == event_type
        and event.event_timestamp == event_timestamp
        and event.source == source
        and event.payload == payload
    )


def _existing_event_for_key(db: Session, idempotency_key: str) -> PaymentEvent | None:
    return db.scalar(
        select(PaymentEvent).where(PaymentEvent.idempotency_key == idempotency_key)
    )


def _return_existing_or_raise_conflict(
    event: PaymentEvent | None,
    *,
    payment_id: UUID,
    event_type: PaymentEventType,
    event_timestamp: datetime,
    source: str,
    payload: Mapping[str, object],
) -> EventIngestionResult:
    if event is None or not _event_matches_request(
        event,
        payment_id=payment_id,
        event_type=event_type,
        event_timestamp=event_timestamp,
        source=source,
        payload=payload,
    ):
        raise IdempotencyConflictError(
            "Idempotency key was already used for a different event."
        )
    return EventIngestionResult(event=event, inserted=False)


def ingest_payment_event(
    db: Session,
    *,
    payment_id: UUID,
    event_type: PaymentEventType,
    event_timestamp: datetime,
    source: str,
    idempotency_key: str,
    payload: Mapping[str, object],
) -> EventIngestionResult:
    existing_event = _existing_event_for_key(db, idempotency_key)
    if existing_event is not None:
        return _return_existing_or_raise_conflict(
            existing_event,
            payment_id=payment_id,
            event_type=event_type,
            event_timestamp=event_timestamp,
            source=source,
            payload=payload,
        )

    payment = db.scalar(
        select(Payment)
        .where(Payment.payment_id == payment_id)
        .with_for_update()
    )
    if payment is None:
        raise PaymentNotFoundError(f"Payment {payment_id} was not found.")

    existing_event = _existing_event_for_key(db, idempotency_key)
    if existing_event is not None:
        return _return_existing_or_raise_conflict(
            existing_event,
            payment_id=payment_id,
            event_type=event_type,
            event_timestamp=event_timestamp,
            source=source,
            payload=payload,
        )

    latest_applied_timestamp = db.scalar(
        select(PaymentEvent.event_timestamp)
        .where(
            PaymentEvent.payment_id == payment_id,
            PaymentEvent.processing_status == EventProcessingStatus.APPLIED,
        )
        .order_by(PaymentEvent.received_at.desc(), PaymentEvent.event_id.desc())
        .limit(1)
    )
    decision = decide_event_transition(
        current_status=payment.status,
        event_type=event_type,
        event_timestamp=event_timestamp,
        latest_applied_event_timestamp=latest_applied_timestamp,
    )

    event = PaymentEvent(
        payment_id=payment_id,
        event_type=event_type,
        event_timestamp=event_timestamp,
        source=source,
        idempotency_key=idempotency_key,
        payload=dict(payload),
        processing_status=decision.processing_status,
        processing_reason=decision.processing_reason,
    )
    db.add(event)
    if decision.processing_status == EventProcessingStatus.APPLIED:
        payment.status = decision.target_status

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        concurrent_event = _existing_event_for_key(db, idempotency_key)
        if concurrent_event is None:
            raise
        return _return_existing_or_raise_conflict(
            concurrent_event,
            payment_id=payment_id,
            event_type=event_type,
            event_timestamp=event_timestamp,
            source=source,
            payload=payload,
        )

    db.refresh(event)
    return EventIngestionResult(event=event, inserted=True)
