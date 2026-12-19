from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest
from pydantic import ValidationError

from transettle.db.enums import PaymentEventType
from transettle.synthetic.envelope import (
    SyntheticEventDeliveryEnvelope,
    SyntheticPaymentEnvelope,
)
from transettle.synthetic.scenarios import (
    FAILED_PAYMENT_MAY_HAVE_DEBIT,
    INITIATED_REACHED_PAYMENT_RAIL,
    SCENARIOS,
    get_scenario,
)

RUN_ID = UUID("10000000-0000-4000-8000-000000000001")
PAYMENT_ID = UUID("20000000-0000-4000-8000-000000000001")
EVENT_ID = UUID("30000000-0000-4000-8000-000000000001")
FIRST_DELIVERY_ID = UUID("40000000-0000-4000-8000-000000000001")
SECOND_DELIVERY_ID = UUID("40000000-0000-4000-8000-000000000002")


def test_all_scenario_definitions():
    assert set(SCENARIOS) == {
        "initiated_pending_success",
        "initiated_success",
        "pending_failed",
        "success_reversed",
        "success_refunded",
        "initiated_reversed",
        "failed_reversed",
    }

    assert tuple(SCENARIOS["initiated_pending_success"].event_types) == (
        PaymentEventType.PAYMENT_INITIATED,
        PaymentEventType.PAYMENT_PENDING,
        PaymentEventType.PAYMENT_SUCCEEDED,
    )
    assert tuple(SCENARIOS["initiated_success"].event_types) == (
        PaymentEventType.PAYMENT_INITIATED,
        PaymentEventType.PAYMENT_SUCCEEDED,
    )
    assert tuple(SCENARIOS["pending_failed"].event_types) == (
        PaymentEventType.PAYMENT_INITIATED,
        PaymentEventType.PAYMENT_PENDING,
        PaymentEventType.PAYMENT_FAILED,
    )
    assert tuple(SCENARIOS["success_reversed"].event_types) == (
        PaymentEventType.PAYMENT_INITIATED,
        PaymentEventType.PAYMENT_SUCCEEDED,
        PaymentEventType.PAYMENT_REVERSED,
    )
    assert tuple(SCENARIOS["success_refunded"].event_types) == (
        PaymentEventType.PAYMENT_INITIATED,
        PaymentEventType.PAYMENT_SUCCEEDED,
        PaymentEventType.PAYMENT_REFUNDED,
    )
    assert tuple(SCENARIOS["initiated_reversed"].event_types) == (
        PaymentEventType.PAYMENT_INITIATED,
        PaymentEventType.PAYMENT_REVERSED,
    )
    assert tuple(SCENARIOS["failed_reversed"].event_types) == (
        PaymentEventType.PAYMENT_INITIATED,
        PaymentEventType.PAYMENT_PENDING,
        PaymentEventType.PAYMENT_FAILED,
        PaymentEventType.PAYMENT_REVERSED,
    )

    with pytest.raises(TypeError):
        SCENARIOS["new_scenario"] = None


def test_unknown_scenario_lookup():
    with pytest.raises(ValueError, match="Unknown synthetic scenario"):
        get_scenario("unknown")


def test_conditional_reversal_assumptions():
    initiated = get_scenario("initiated_reversed")
    failed = get_scenario("failed_reversed")

    assert initiated.conditional_reversal_assumption == INITIATED_REACHED_PAYMENT_RAIL
    assert failed.conditional_reversal_assumption == FAILED_PAYMENT_MAY_HAVE_DEBIT


def payment_values(**overrides):
    values = {
        "run_id": RUN_ID,
        "payment_id": PAYMENT_ID,
        "scenario": "initiated_pending_success",
        "amount_paise": 125000,
        "currency": "INR",
        "payer_id": "synthetic-payer-000001",
        "payee_id": "synthetic-payee-000017",
        "created_timestamp": datetime(2026, 12, 17, 8, 0, tzinfo=UTC),
        "generated_at": datetime(2026, 12, 17, 8, 0, 1, tzinfo=UTC),
    }
    values.update(overrides)
    return values


def event_values(**overrides):
    values = {
        "run_id": RUN_ID,
        "payment_id": PAYMENT_ID,
        "event_id": EVENT_ID,
        "event_sequence": 2,
        "event_type": PaymentEventType.PAYMENT_PENDING,
        "event_timestamp": datetime(2026, 12, 17, 8, 10, tzinfo=UTC),
        "source": "transettle.synthetic",
        "payload": {"attempt": 1},
        "idempotency_key": "synthetic:test:payment:0000000001:event:0000000002",
        "delivery_record_id": FIRST_DELIVERY_ID,
        "delivery_order": 2,
        "generated_at": datetime(2026, 12, 17, 8, 10, 1, tzinfo=UTC),
        "scenario": "initiated_pending_success",
    }
    values.update(overrides)
    return values


def test_valid_payment_envelope():
    envelope = SyntheticPaymentEnvelope(**payment_values())

    assert envelope.schema_version == "1.0"
    assert envelope.generator_version == "1.0.0"
    assert envelope.record_type == "payment"
    assert envelope.amount_paise == 125000
    assert isinstance(envelope.run_id, UUID)
    assert isinstance(envelope.payment_id, UUID)


def test_valid_event_delivery_envelope():
    envelope = SyntheticEventDeliveryEnvelope(**event_values())

    assert envelope.schema_version == "1.0"
    assert envelope.generator_version == "1.0.0"
    assert envelope.record_type == "payment_event"
    assert envelope.event_type == PaymentEventType.PAYMENT_PENDING


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("amount_paise", 0),
        ("amount_paise", -1),
        ("amount_paise", True),
        ("currency", "USD"),
        ("payer_id", "payer-000001"),
        ("payer_id", "synthetic-payer-1"),
        ("payee_id", "payee-000001"),
        ("payee_id", "synthetic-payee-ABC123"),
    ],
)
def test_invalid_payment_values(field, value):
    with pytest.raises(ValidationError):
        SyntheticPaymentEnvelope(**payment_values(**{field: value}))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("event_sequence", 0),
        ("event_sequence", True),
        ("delivery_order", 0),
        ("delivery_order", False),
        ("source", ""),
        ("source", "x" * 51),
        ("idempotency_key", ""),
        ("idempotency_key", "x" * 129),
    ],
)
def test_invalid_event_values(field, value):
    with pytest.raises(ValidationError):
        SyntheticEventDeliveryEnvelope(**event_values(**{field: value}))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (
            "created_timestamp",
            datetime(2026, 12, 17, 8, 0),
        ),
        (
            "generated_at",
            datetime(2026, 12, 17, 8, 0),
        ),
    ],
)
def test_naive_payment_timestamps_are_rejected(field, value):
    with pytest.raises(ValidationError):
        SyntheticPaymentEnvelope(**payment_values(**{field: value}))


def test_naive_event_timestamp_is_rejected():
    with pytest.raises(ValidationError):
        SyntheticEventDeliveryEnvelope(
            **event_values(event_timestamp=datetime(2026, 12, 17, 8, 10))
        )


def test_timezone_offsets_are_normalized_to_utc():
    local = timezone(timedelta(hours=5, minutes=30))
    payment = SyntheticPaymentEnvelope(
        **payment_values(
            created_timestamp=datetime(2026, 12, 17, 13, 30, tzinfo=local),
            generated_at=datetime(2026, 12, 17, 13, 30, 1, tzinfo=local),
        )
    )
    event = SyntheticEventDeliveryEnvelope(
        **event_values(
            event_timestamp=datetime(2026, 12, 17, 13, 40, tzinfo=local),
            generated_at=datetime(2026, 12, 17, 13, 40, 1, tzinfo=local),
        )
    )

    assert payment.created_timestamp == datetime(2026, 12, 17, 8, 0, tzinfo=UTC)
    assert payment.generated_at == datetime(2026, 12, 17, 8, 0, 1, tzinfo=UTC)
    assert event.event_timestamp == datetime(2026, 12, 17, 8, 10, tzinfo=UTC)


def test_payment_and_event_envelopes_are_immutable():
    payment = SyntheticPaymentEnvelope(**payment_values())
    event = SyntheticEventDeliveryEnvelope(**event_values())

    with pytest.raises((TypeError, ValueError)):
        payment.amount_paise = 1

    with pytest.raises((TypeError, ValueError)):
        event.delivery_order = 99


def test_duplicate_delivery_preserves_event_identity():
    first = SyntheticEventDeliveryEnvelope(**event_values(delivery_order=2))
    duplicate = SyntheticEventDeliveryEnvelope(
        **event_values(
            delivery_record_id=SECOND_DELIVERY_ID,
            delivery_order=4,
        )
    )

    assert duplicate.event_id == first.event_id
    assert duplicate.idempotency_key == first.idempotency_key
    assert duplicate.event_type == first.event_type
    assert duplicate.event_timestamp == first.event_timestamp
    assert duplicate.delivery_record_id != first.delivery_record_id


def test_nested_payload_is_deeply_immutable():
    envelope = SyntheticEventDeliveryEnvelope(
        **event_values(
            payload={
                "nested": {
                    "items": [1, True, None, 2.5, "text"],
                }
            }
        )
    )

    with pytest.raises(TypeError):
        envelope.payload["nested"]["items"] = []

    with pytest.raises(TypeError):
        envelope.payload["new_key"] = "value"

    nested_items = envelope.payload["nested"]["items"]
    with pytest.raises(AttributeError):
        nested_items.append(3)


def test_later_original_payload_mutation_does_not_change_model():
    original = {
        "nested": {
            "items": [1, 2, 3],
        }
    }
    envelope = SyntheticEventDeliveryEnvelope(
        **event_values(payload=original)
    )

    original["nested"]["items"].append(4)
    original["added"] = True

    assert envelope.to_json_payload() == {
        "nested": {
            "items": [1, 2, 3],
        }
    }


def test_valid_nested_payload_has_deterministic_json_conversion():
    envelope = SyntheticEventDeliveryEnvelope(
        **event_values(
            payload={
                "z": [3, {"b": 2, "a": 1}],
                "a": None,
            }
        )
    )

    assert envelope.to_json_payload() == {
        "a": None,
        "z": [3, {"a": 1, "b": 2}],
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"bad": float("inf")},
        {"bad": float("-inf")},
        {"bad": float("nan")},
        {1: "non-string-key"},
        {"bad": (1, 2)},
        {"bad": {1, 2}},
        {"bad": object()},
    ],
)
def test_payload_rejects_non_json_values(payload):
    with pytest.raises(ValidationError):
        SyntheticEventDeliveryEnvelope(**event_values(payload=payload))


def test_payload_rejects_non_dictionary_top_level():
    with pytest.raises(ValidationError):
        SyntheticEventDeliveryEnvelope(**event_values(payload=[1, 2]))


def test_whitespace_only_source_is_rejected():
    with pytest.raises(ValidationError):
        SyntheticEventDeliveryEnvelope(**event_values(source="   "))


def test_every_scenario_event_sequence_pair():
    for scenario_name, scenario in SCENARIOS.items():
        for position, event_type in enumerate(scenario.event_types, start=1):
            envelope = SyntheticEventDeliveryEnvelope(
                **event_values(
                    scenario=scenario_name,
                    event_sequence=position,
                    event_type=event_type,
                )
            )
            assert envelope.event_sequence == position
            assert envelope.event_type == event_type


def test_invalid_event_sequence_is_rejected():
    with pytest.raises(ValidationError):
        SyntheticEventDeliveryEnvelope(
            **event_values(
                scenario="initiated_success",
                event_sequence=3,
                event_type=PaymentEventType.PAYMENT_SUCCEEDED,
            )
        )


@pytest.mark.parametrize(
    ("scenario", "event_sequence", "event_type"),
    [
        (
            "initiated_pending_success",
            2,
            PaymentEventType.PAYMENT_SUCCEEDED,
        ),
        (
            "initiated_success",
            1,
            PaymentEventType.PAYMENT_PENDING,
        ),
        (
            "failed_reversed",
            4,
            PaymentEventType.PAYMENT_FAILED,
        ),
    ],
)
def test_mismatched_event_type_is_rejected(
    scenario,
    event_sequence,
    event_type,
):
    with pytest.raises(ValidationError):
        SyntheticEventDeliveryEnvelope(
            **event_values(
                scenario=scenario,
                event_sequence=event_sequence,
                event_type=event_type,
            )
        )


def test_extra_event_envelope_field_is_rejected():
    values = event_values()
    values["unexpected"] = True

    with pytest.raises(ValidationError):
        SyntheticEventDeliveryEnvelope(**values)


def test_raw_metadata_remains_outside_phase_one_api_fields():
    envelope = SyntheticEventDeliveryEnvelope(**event_values())

    assert set(envelope.model_dump()) >= {
        "run_id",
        "payment_id",
        "event_id",
        "event_sequence",
        "event_type",
        "event_timestamp",
        "source",
        "payload",
        "idempotency_key",
        "delivery_record_id",
        "delivery_order",
        "generated_at",
        "scenario",
    }

    phase_one_api_fields = {
        "event_type",
        "event_timestamp",
        "source",
        "payload",
    }
    assert phase_one_api_fields <= set(envelope.model_dump())

    raw_only_fields = {
        "run_id",
        "event_id",
        "event_sequence",
        "delivery_record_id",
        "delivery_order",
        "generated_at",
        "scenario",
        "schema_version",
        "generator_version",
        "record_type",
    }
    assert raw_only_fields.isdisjoint(phase_one_api_fields)
