from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from transettle.db.enums import EventProcessingStatus, PaymentStatus
from transettle.db.models import Payment, PaymentEvent


@dataclass(frozen=True)
class SystemReconciliationSummary:
    total_payments: int
    payment_status_counts: dict[str, int]
    total_events: int
    event_disposition_counts: dict[str, int]
    reconciliation_required: bool
    latest_received_at: datetime | None


def summarize_system_reconciliation(
    db: Session,
) -> SystemReconciliationSummary:
    """Summarize current payment and event disposition state without modifying history."""

    payment_rows = db.execute(
        select(Payment.status, func.count(Payment.payment_id))
        .group_by(Payment.status)
    ).all()

    payment_status_counts = {
        status.value: 0
        for status in PaymentStatus
    }
    for status, count in payment_rows:
        if isinstance(status, str):
            status = PaymentStatus(status)
        payment_status_counts[status.value] = int(count)

    event_rows = db.execute(
        select(
            PaymentEvent.processing_status,
            func.count(PaymentEvent.event_id),
        )
        .group_by(PaymentEvent.processing_status)
    ).all()

    event_disposition_counts = {
        status.value: 0
        for status in EventProcessingStatus
    }
    for status, count in event_rows:
        if isinstance(status, str):
            status = EventProcessingStatus(status)
        event_disposition_counts[status.value] = int(count)

    latest_received = db.execute(
        select(func.max(PaymentEvent.received_at))
    ).scalar_one_or_none()

    total_payments = sum(payment_status_counts.values())
    total_events = sum(event_disposition_counts.values())
    deferred = event_disposition_counts[EventProcessingStatus.DEFERRED.value]

    return SystemReconciliationSummary(
        total_payments=total_payments,
        payment_status_counts=payment_status_counts,
        total_events=total_events,
        event_disposition_counts=event_disposition_counts,
        reconciliation_required=deferred > 0,
        latest_received_at=latest_received,
    )
