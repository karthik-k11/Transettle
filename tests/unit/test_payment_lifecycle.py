from datetime import UTC, datetime, timedelta

import pytest

from transettle.db.enums import EventProcessingStatus, PaymentEventType, PaymentStatus
from transettle.services.payment_lifecycle import (
    ALLOWED_TRANSITIONS,
    EVENT_TARGET_STATUS,
    decide_event_transition,
)

EVENT_FOR_TARGET = {
    target: event_type for event_type, target in EVENT_TARGET_STATUS.items()
}


@pytest.mark.parametrize(
    ("current_status", "target_status"),
    [
        (current, target)
        for current in PaymentStatus
        for target in PaymentStatus
    ],
)
def test_transition_matrix(current_status, target_status):
    event_type = EVENT_FOR_TARGET[target_status]
    decision = decide_event_transition(
        current_status=current_status,
        event_type=event_type,
        event_timestamp=datetime.now(UTC),
        latest_applied_event_timestamp=None,
    )

    if target_status == current_status:
        assert decision.processing_status == EventProcessingStatus.NO_OP
    elif target_status in ALLOWED_TRANSITIONS[current_status]:
        assert decision.processing_status == EventProcessingStatus.APPLIED
        assert decision.target_status == target_status
    else:
        assert decision.processing_status == EventProcessingStatus.REJECTED
        assert decision.target_status == target_status


@pytest.mark.parametrize(
    ("current_status", "event_type"),
    [
        (PaymentStatus.INITIATED, PaymentEventType.PAYMENT_REVERSED),
        (PaymentStatus.FAILED, PaymentEventType.PAYMENT_REVERSED),
    ],
)
def test_conditional_reversal_transitions_are_allowed(current_status, event_type):
    decision = decide_event_transition(
        current_status=current_status,
        event_type=event_type,
        event_timestamp=datetime.now(UTC),
        latest_applied_event_timestamp=None,
    )

    assert decision.processing_status == EventProcessingStatus.APPLIED
    assert decision.target_status == PaymentStatus.REVERSED


def test_illegal_older_event_is_deferred_for_reconciliation():
    latest_event_timestamp = datetime.now(UTC)
    decision = decide_event_transition(
        current_status=PaymentStatus.SUCCESS,
        event_type=PaymentEventType.PAYMENT_PENDING,
        event_timestamp=latest_event_timestamp - timedelta(seconds=1),
        latest_applied_event_timestamp=latest_event_timestamp,
    )

    assert decision.processing_status == EventProcessingStatus.DEFERRED
    assert decision.target_status == PaymentStatus.PENDING
    assert decision.processing_reason is not None


def test_legal_transition_is_not_rejected_based_on_timestamp_order():
    latest_event_timestamp = datetime.now(UTC)
    decision = decide_event_transition(
        current_status=PaymentStatus.PENDING,
        event_type=PaymentEventType.PAYMENT_SUCCEEDED,
        event_timestamp=latest_event_timestamp - timedelta(seconds=1),
        latest_applied_event_timestamp=latest_event_timestamp,
    )

    assert decision.processing_status == EventProcessingStatus.APPLIED
    assert decision.target_status == PaymentStatus.SUCCESS
