from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from transettle.db.enums import EventProcessingStatus, PaymentStatus
from transettle.db.models import Payment, PaymentEvent


@dataclass(frozen=True)
class PaymentReconciliationSummary:
    payment_id: UUID
    current_status: PaymentStatus
    total_events: int
    applied: int
    no_op: int
    deferred: int
    rejected: int
    latest_applied_event_timestamp: datetime | None
    latest_received_at: datetime | None
    reconciliation_required: bool

    @property
    def is_clean(self) -> bool:
        return self.reconciliation_required is False and self.rejected == 0


class PaymentNotFoundError(LookupError):
    pass


def summarize_payment_reconciliation(
    db: Session,
    *,
    payment_id: UUID,
) -> PaymentReconciliationSummary:
    """Summarize payment event dispositions without replaying or rewriting history."""

    payment = db.get(Payment, payment_id)
    if payment is None:
        raise PaymentNotFoundError(f"Payment {payment_id} was not found.")

    count_rows = db.execute(
        select(
            PaymentEvent.processing_status,
            func.count(PaymentEvent.event_id),
        )
        .where(PaymentEvent.payment_id == payment_id)
        .group_by(PaymentEvent.processing_status)
    ).all()

    counts = {status: 0 for status in EventProcessingStatus}
    for status, count in count_rows:
        if isinstance(status, str):
            status = EventProcessingStatus(status)
        counts[status] = int(count)

    latest_applied = db.execute(
        select(func.max(PaymentEvent.event_timestamp))
        .where(
            PaymentEvent.payment_id == payment_id,
            PaymentEvent.processing_status == EventProcessingStatus.APPLIED,
        )
    ).scalar_one_or_none()

    latest_received = db.execute(
        select(func.max(PaymentEvent.received_at))
        .where(PaymentEvent.payment_id == payment_id)
    ).scalar_one_or_none()

    total_events = sum(counts.values())
    deferred = counts[EventProcessingStatus.DEFERRED]
    rejected = counts[EventProcessingStatus.REJECTED]

    return PaymentReconciliationSummary(
        payment_id=payment_id,
        current_status=payment.status,
        total_events=total_events,
        applied=counts[EventProcessingStatus.APPLIED],
        no_op=counts[EventProcessingStatus.NO_OP],
        deferred=deferred,
        rejected=rejected,
        latest_applied_event_timestamp=latest_applied,
        latest_received_at=latest_received,
        reconciliation_required=deferred > 0,
    )
