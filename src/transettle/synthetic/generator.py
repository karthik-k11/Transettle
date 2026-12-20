from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from random import Random

from transettle.db.enums import PaymentEventType
from transettle.synthetic.config import GenerationConfig
from transettle.synthetic.envelope import (
    SyntheticEventDeliveryEnvelope,
    SyntheticPaymentEnvelope,
)
from transettle.synthetic.ids import (
    derive_delivery_record_id,
    derive_event_id,
    derive_idempotency_key,
    derive_payment_id,
    derive_run_id,
)
from transettle.synthetic.scenarios import get_scenario

ELIGIBLE_MODIFIER_EVENTS = frozenset(
    {
        PaymentEventType.PAYMENT_PENDING,
        PaymentEventType.PAYMENT_SUCCEEDED,
        PaymentEventType.PAYMENT_FAILED,
        PaymentEventType.PAYMENT_REVERSED,
        PaymentEventType.PAYMENT_REFUNDED,
    }
)

EVENT_OFFSETS = {
    PaymentEventType.PAYMENT_PENDING: timedelta(seconds=10),
    PaymentEventType.PAYMENT_SUCCEEDED: timedelta(seconds=30),
    PaymentEventType.PAYMENT_FAILED: timedelta(seconds=20),
    PaymentEventType.PAYMENT_REVERSED: timedelta(hours=1),
    PaymentEventType.PAYMENT_REFUNDED: timedelta(hours=24),
}


@dataclass(frozen=True)
class SyntheticPaymentRunItem:
    """One generated payment and its original/delivered event records."""

    payment: SyntheticPaymentEnvelope
    event_deliveries: tuple[SyntheticEventDeliveryEnvelope, ...]


class SyntheticGenerator:
    """Streaming deterministic synthetic payment and event generator."""

    def __init__(self, config: GenerationConfig) -> None:
        self.config = config
        self.run_id = derive_run_id(config)

    def iter_run(self) -> Iterator[SyntheticPaymentRunItem]:
        """Generate one payment and its event deliveries at a time."""

        for payment_index in range(1, self.config.payment_count + 1):
            yield self.generate_payment(payment_index)

    def generate_payment(
        self,
        payment_index: int,
    ) -> SyntheticPaymentRunItem:
        """Generate a payment and event deliveries for one payment index."""

        if payment_index < 1 or payment_index > self.config.payment_count:
            raise ValueError("payment_index is outside the configured payment count")

        payment_id = derive_payment_id(self.run_id, payment_index)
        created_timestamp = self._payment_timestamp(payment_index)
        scenario_name = self._choose_scenario(payment_index)

        rng = Random(f"{self.config.seed}:{payment_index}:values")
        amount_paise = rng.randint(100, 100_000_000)
        payer_suffix = payment_index % 1_000_000
        payee_suffix = ((payment_index * 7919) % 1_000_000)

        payment = SyntheticPaymentEnvelope(
            run_id=self.run_id,
            payment_id=payment_id,
            scenario=scenario_name,
            amount_paise=amount_paise,
            currency="INR",
            payer_id=f"synthetic-payer-{payer_suffix:06d}",
            payee_id=f"synthetic-payee-{payee_suffix:06d}",
            created_timestamp=created_timestamp,
            generated_at=created_timestamp,
        )

        event_deliveries = self._generate_events(
            payment_index=payment_index,
            payment_id=payment_id,
            scenario_name=scenario_name,
            created_timestamp=created_timestamp,
        )
        return SyntheticPaymentRunItem(
            payment=payment,
            event_deliveries=event_deliveries,
        )

    def _choose_scenario(self, payment_index: int) -> str:
        rng = Random(f"{self.config.seed}:{payment_index}:scenario")
        roll = rng.randrange(100)
        distribution = self.config.scenario_distribution
        cumulative = 0
        scenario_names = (
            ("initiated_pending_success", distribution.initiated_pending_success),
            ("initiated_success", distribution.initiated_success),
            ("pending_failed", distribution.pending_failed),
            ("success_reversed", distribution.success_reversed),
            ("success_refunded", distribution.success_refunded),
            ("initiated_reversed", distribution.initiated_reversed),
            ("failed_reversed", distribution.failed_reversed),
        )
        for name, weight in scenario_names:
            cumulative += weight
            if roll < cumulative:
                return name
        raise RuntimeError("scenario distribution did not select a scenario")

    def _payment_timestamp(self, payment_index: int) -> datetime:
        total_microseconds = (
            (self.config.end - self.config.start).days * 86_400_000_000
            + (self.config.end - self.config.start).seconds * 1_000_000
            + (self.config.end - self.config.start).microseconds
        )
        elapsed_microseconds = (
            total_microseconds * payment_index
            // (self.config.payment_count + 1)
        )
        return (
            self.config.start
            + timedelta(microseconds=elapsed_microseconds)
        ).astimezone(UTC)

    def _event_timestamp(
        self,
        created_timestamp: datetime,
        event_type: PaymentEventType,
    ) -> datetime:
        if event_type == PaymentEventType.PAYMENT_INITIATED:
            return created_timestamp
        remaining = self.config.end - created_timestamp
        offset = EVENT_OFFSETS[event_type]
        if remaining <= timedelta(0):
            return self.config.end
        if offset > remaining:
            return self.config.end
        return created_timestamp + offset

    def _generate_events(
        self,
        *,
        payment_index: int,
        payment_id,
        scenario_name: str,
        created_timestamp: datetime,
    ) -> tuple[SyntheticEventDeliveryEnvelope, ...]:
        scenario = get_scenario(scenario_name)
        original_deliveries: list[SyntheticEventDeliveryEnvelope] = []

        for event_sequence, event_type in enumerate(
            scenario.event_types,
            start=1,
        ):
            event_id = derive_event_id(
                payment_id,
                event_sequence,
                event_type.value,
            )
            idempotency_key = derive_idempotency_key(
                self.run_id,
                payment_index,
                event_sequence,
            )
            delivery_record_id = derive_delivery_record_id(
                event_id,
                delivery_sequence=1,
            )
            event_timestamp = self._event_timestamp(
                created_timestamp,
                event_type,
            )
            original_deliveries.append(
                SyntheticEventDeliveryEnvelope(
                    run_id=self.run_id,
                    payment_id=payment_id,
                    event_id=event_id,
                    event_sequence=event_sequence,
                    event_type=event_type,
                    event_timestamp=event_timestamp,
                    source="transettle.synthetic",
                    payload={
                        "scenario": scenario_name,
                        "synthetic": True,
                    },
                    idempotency_key=idempotency_key,
                    delivery_record_id=delivery_record_id,
                    delivery_order=event_sequence,
                    generated_at=created_timestamp,
                    scenario=scenario_name,
                )
            )

        modifier_rng = Random(f"{self.config.seed}:{payment_index}:modifiers")
        duplicate_selected = self._modifier_selected(
            modifier_rng,
            self.config.duplicate_rate,
        )
        delayed_selected = self._modifier_selected(
            modifier_rng,
            self.config.out_of_order_rate,
        )

        if delayed_selected:
            eligible = [
                delivery
                for delivery in original_deliveries
                if delivery.event_type in ELIGIBLE_MODIFIER_EVENTS
            ]
            if eligible:
                delayed_index = modifier_rng.randrange(len(eligible))
                delayed = eligible[delayed_index]
                reordered = [
                    delivery
                    for delivery in original_deliveries
                    if delivery.event_id != delayed.event_id
                ]
                reordered.append(delayed)
                original_deliveries = [
                    delivery.model_copy(
                        update={"delivery_order": order}
                    )
                    for order, delivery in enumerate(reordered, start=1)
                ]

        deliveries = list(original_deliveries)
        if duplicate_selected:
            eligible = [
                delivery
                for delivery in original_deliveries
                if delivery.event_type in ELIGIBLE_MODIFIER_EVENTS
            ]
            if eligible:
                duplicate_index = modifier_rng.randrange(len(eligible))
                original = eligible[duplicate_index]
                duplicate_delivery_id = derive_delivery_record_id(
                    original.event_id,
                    delivery_sequence=2,
                )
                deliveries.append(
                    SyntheticEventDeliveryEnvelope(
                        run_id=original.run_id,
                        payment_id=original.payment_id,
                        event_id=original.event_id,
                        event_sequence=original.event_sequence,
                        event_type=original.event_type,
                        event_timestamp=original.event_timestamp,
                        source=original.source,
                        payload=original.to_json_payload(),
                        idempotency_key=original.idempotency_key,
                        delivery_record_id=duplicate_delivery_id,
                        delivery_order=len(deliveries) + 1,
                        generated_at=original.generated_at,
                        scenario=original.scenario,
                    )
                )

        return tuple(deliveries)

    @staticmethod
    def _modifier_selected(rng: Random, rate: Decimal) -> bool:
        bucket_count = 1_000_000
        roll = rng.randrange(bucket_count)
        threshold = rate * bucket_count
        return Decimal(roll) < threshold
