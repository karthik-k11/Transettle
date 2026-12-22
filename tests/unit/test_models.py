
import uuid

from sqlalchemy import UniqueConstraint

from transettle.db.base import Base
from transettle.db.enums import EventProcessingStatus, PaymentEventType, PaymentStatus
from transettle.db.models import Payment, PaymentEvent


def test_payment_uuid_default():
    uuid_default = Payment.__table__.c.payment_id.default.arg

    assert callable(uuid_default)
    assert isinstance(uuid_default(None), uuid.UUID)


def test_payment_default_values():
    assert Payment.__table__.c.currency.default.arg == "INR"
    assert Payment.__table__.c.status.default.arg == PaymentStatus.INITIATED


def test_payment_supports_all_lifecycle_statuses():
    expected_statuses = {
        "initiated",
        "pending",
        "success",
        "failed",
        "reversed",
        "refunded",
    }

    assert {status.value for status in PaymentStatus} == expected_statuses


def test_payment_event_supports_all_event_types():
    expected_event_types = {
        "payment_initiated",
        "payment_pending",
        "payment_succeeded",
        "payment_failed",
        "payment_reversed",
        "payment_refunded",
    }

    assert {
        event_type.value for event_type in PaymentEventType
    } == expected_event_types


def test_payment_model_table_constraints():
    constraint_names = {
        constraint.name for constraint in Payment.__table__.constraints
    }

    assert "ck_payments_amount_positive" in constraint_names
    assert "ck_payments_currency_length" in constraint_names


def test_payment_idempotency_key_constraint():
    unique_constraints = [
        constraint
        for constraint in Payment.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert any(
        [column.name for column in constraint.columns] == ["idempotency_key"]
        for constraint in unique_constraints
    )
    assert Payment.__table__.columns["idempotency_key"].nullable is True


def test_payment_required_columns_are_non_nullable():
    required_columns = {
        "amount_paise",
        "currency",
        "payer_id",
        "payee_id",
        "status",
        "created_at",
        "updated_at",
    }

    for column_name in required_columns:
        assert Payment.__table__.columns[column_name].nullable is False


def test_payment_event_uuid_default():
    uuid_default = PaymentEvent.__table__.c.event_id.default.arg

    assert callable(uuid_default)
    assert isinstance(uuid_default(None), uuid.UUID)


def test_payment_event_default_payload():
    payload_default = PaymentEvent.__table__.c.payload.default.arg

    assert callable(payload_default)
    assert payload_default(None) == {}


def test_payment_event_processing_statuses():
    assert {status.value for status in EventProcessingStatus} == {
        "applied",
        "no_op",
        "deferred",
        "rejected",
    }


def test_payment_event_processing_fields():
    columns = PaymentEvent.__table__.columns

    assert columns["processing_status"].nullable is False
    assert columns["processing_status"].default.arg == EventProcessingStatus.DEFERRED
    assert columns["processing_reason"].nullable is True
    assert "ck_payment_events_processing_status" in {
        constraint.name for constraint in PaymentEvent.__table__.constraints
    }


def test_payment_event_idempotency_constraint():
    unique_constraints = [
        constraint
        for constraint in PaymentEvent.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert any(
        [column.name for column in constraint.columns] == ["idempotency_key"]
        for constraint in unique_constraints
    )


def test_payment_event_references_payment_table():
    payment_id_column = PaymentEvent.__table__.columns["payment_id"]
    foreign_keys = list(payment_id_column.foreign_keys)

    assert len(foreign_keys) == 1
    assert foreign_keys[0].target_fullname == "payments.payment_id"
    assert foreign_keys[0].ondelete == "RESTRICT"


def test_payment_event_timestamp_is_timezone_aware():
    table = PaymentEvent.__table__

    assert table.columns["event_timestamp"].type.timezone is True
    assert table.columns["received_at"].type.timezone is True


def test_payment_event_has_payment_timestamp_index():
    indexes = PaymentEvent.__table__.indexes

    assert any(
        index.name == "ix_payment_events_payment_timestamp"
        for index in indexes
    )


def test_both_models_use_transettle_base():
    assert Payment.metadata is Base.metadata
    assert PaymentEvent.metadata is Base.metadata