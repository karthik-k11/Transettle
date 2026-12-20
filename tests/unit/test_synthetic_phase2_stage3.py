from datetime import UTC

from transettle.db.enums import PaymentEventType
from transettle.synthetic.config import GenerationConfig
from transettle.synthetic.generator import SyntheticGenerator


def valid_config(**overrides) -> GenerationConfig:
    values = {
        "seed": 2026,
        "start": "2026-12-17T00:00:00Z",
        "end": "2026-12-18T00:00:00Z",
        "payment_count": 100,
    }
    values.update(overrides)
    return GenerationConfig.model_validate(values)


def test_generator_is_deterministic():
    config = valid_config()
    first = list(SyntheticGenerator(config).iter_run())
    second = list(SyntheticGenerator(config).iter_run())

    assert [
        (item.payment.model_dump_json(), item.event_deliveries)
        for item in first
    ] == [
        (item.payment.model_dump_json(), item.event_deliveries)
        for item in second
    ]


def test_default_count_and_raw_envelope_validation():
    items = list(SyntheticGenerator(valid_config()).iter_run())

    assert len(items) == 100
    assert all(item.payment.amount_paise > 0 for item in items)
    assert all(item.payment.currency == "INR" for item in items)
    assert all(item.payment.created_timestamp.tzinfo is UTC for item in items)
    assert all(
        item.payment.payer_id.startswith("synthetic-payer-")
        for item in items
    )
    assert all(
        item.payment.payee_id.startswith("synthetic-payee-")
        for item in items
    )


def test_initial_event_is_preserved_for_every_payment():
    items = list(SyntheticGenerator(valid_config(payment_count=10)).iter_run())

    for item in items:
        original_initial_events = [
            delivery
            for delivery in item.event_deliveries
            if delivery.event_type == PaymentEventType.PAYMENT_INITIATED
            and delivery.delivery_record_id != delivery.event_id
        ]
        assert original_initial_events


def test_each_payment_gets_one_eligible_scenario_sequence():
    items = list(SyntheticGenerator(valid_config(payment_count=20)).iter_run())

    expected_sequences = {
        "initiated_pending_success": (
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_PENDING,
            PaymentEventType.PAYMENT_SUCCEEDED,
        ),
        "initiated_success": (
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_SUCCEEDED,
        ),
        "pending_failed": (
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_PENDING,
            PaymentEventType.PAYMENT_FAILED,
        ),
        "success_reversed": (
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_SUCCEEDED,
            PaymentEventType.PAYMENT_REVERSED,
        ),
        "success_refunded": (
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_SUCCEEDED,
            PaymentEventType.PAYMENT_REFUNDED,
        ),
        "initiated_reversed": (
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_REVERSED,
        ),
        "failed_reversed": (
            PaymentEventType.PAYMENT_INITIATED,
            PaymentEventType.PAYMENT_PENDING,
            PaymentEventType.PAYMENT_FAILED,
            PaymentEventType.PAYMENT_REVERSED,
        ),
    }

    for item in items:
        scenario_deliveries = [
            delivery
            for delivery in item.event_deliveries
            if delivery.event_type != PaymentEventType.PAYMENT_INITIATED
            or delivery.event_sequence == 1
        ]
        unique_events = {
            delivery.event_id: delivery
            for delivery in scenario_deliveries
        }
        original_types = tuple(
            delivery.event_type
            for delivery in sorted(
                unique_events.values(),
                key=lambda delivery: delivery.event_sequence,
            )
        )
        assert original_types == expected_sequences[item.payment.scenario]


def test_duplicate_delivery_can_be_represented():
    config = valid_config(
        payment_count=100,
        duplicate_rate="1",
        out_of_order_rate="0",
    )
    items = list(SyntheticGenerator(config).iter_run())

    for item in items:
        unique_ids = {delivery.event_id for delivery in item.event_deliveries}
        assert len(item.event_deliveries) > len(unique_ids)

        for event_id in unique_ids:
            deliveries = [
                delivery
                for delivery in item.event_deliveries
                if delivery.event_id == event_id
            ]
            if len(deliveries) > 1:
                assert all(
                    delivery.idempotency_key == deliveries[0].idempotency_key
                    for delivery in deliveries
                )
                assert len(
                    {delivery.delivery_record_id for delivery in deliveries}
                ) == len(deliveries)


def test_out_of_order_preserves_event_identity_and_timestamp():
    config = valid_config(
        payment_count=100,
        duplicate_rate="0",
        out_of_order_rate="1",
    )
    items = list(SyntheticGenerator(config).iter_run())

    for item in items:
        unique_events = {
            delivery.event_id: delivery
            for delivery in item.event_deliveries
        }
        assert len(unique_events) == len(item.event_deliveries)
        timestamps = [
            delivery.event_timestamp
            for delivery in unique_events.values()
        ]
        assert all(timestamp.tzinfo is UTC for timestamp in timestamps)
