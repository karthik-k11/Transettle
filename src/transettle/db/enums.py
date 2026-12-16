
from enum import StrEnum


class PaymentStatus(StrEnum):
    INITIATED = "initiated"
    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    REVERSED = "reversed"
    REFUNDED = "refunded"


class PaymentEventType(StrEnum):
    PAYMENT_INITIATED = "payment_initiated"
    PAYMENT_PENDING = "payment_pending"
    PAYMENT_SUCCEEDED = "payment_succeeded"
    PAYMENT_FAILED = "payment_failed"
    PAYMENT_REVERSED = "payment_reversed"
    PAYMENT_REFUNDED = "payment_refunded"


class EventProcessingStatus(StrEnum):
    APPLIED = "applied"
    NO_OP = "no_op"
    DEFERRED = "deferred"
    REJECTED = "rejected"