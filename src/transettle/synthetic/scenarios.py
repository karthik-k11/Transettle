from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from transettle.db.enums import PaymentEventType


@dataclass(frozen=True)
class ScenarioDefinition:
    """An approved synthetic payment lifecycle scenario."""

    name: str
    event_types: tuple[PaymentEventType, ...]
    conditional_reversal_assumption: str | None = None


INITIATED_REACHED_PAYMENT_RAIL: Final = (
    "Initiated may have reached the payment rail."
)
FAILED_PAYMENT_MAY_HAVE_DEBIT: Final = (
    "Failed may still have a debit awaiting reversal."
)

SCENARIOS: Final = MappingProxyType({
    "initiated_pending_success": ScenarioDefinition(
        name="initiated_pending_success",
        event_types=(
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_PENDING,
            PaymentEventType.PAYMENT_SUCCEEDED,
        ),
    ),
    "initiated_success": ScenarioDefinition(
        name="initiated_success",
        event_types=(
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_SUCCEEDED,
        ),
    ),
    "pending_failed": ScenarioDefinition(
        name="pending_failed",
        event_types=(
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_PENDING,
            PaymentEventType.PAYMENT_FAILED,
        ),
    ),
    "success_reversed": ScenarioDefinition(
        name="success_reversed",
        event_types=(
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_SUCCEEDED,
            PaymentEventType.PAYMENT_REVERSED,
        ),
    ),
    "success_refunded": ScenarioDefinition(
        name="success_refunded",
        event_types=(
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_SUCCEEDED,
            PaymentEventType.PAYMENT_REFUNDED,
        ),
    ),
    "initiated_reversed": ScenarioDefinition(
        name="initiated_reversed",
        event_types=(
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_REVERSED,
        ),
        conditional_reversal_assumption=INITIATED_REACHED_PAYMENT_RAIL,
    ),
    "failed_reversed": ScenarioDefinition(
        name="failed_reversed",
        event_types=(
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_PENDING,
            PaymentEventType.PAYMENT_FAILED,
            PaymentEventType.PAYMENT_REVERSED,
        ),
        conditional_reversal_assumption=FAILED_PAYMENT_MAY_HAVE_DEBIT,
    ),
})


def get_scenario(name: str) -> ScenarioDefinition:
    """Retrieve an approved scenario by exact name."""

    try:
        return SCENARIOS[name]
    except KeyError:
        raise ValueError(f"Unknown synthetic scenario: {name}") from None
