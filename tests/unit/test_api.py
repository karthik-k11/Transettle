
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from transettle.api.dependencies import (
    require_authenticated_user,
    require_monitoring_access,
)
from transettle.api.main import app
from transettle.api.schemas import PaymentEventRead, PaymentRead
from transettle.core.metrics import application_metrics
from transettle.db.engine import engine
from transettle.db.enums import EventProcessingStatus, PaymentEventType, PaymentStatus
from transettle.db.models import Payment, PaymentEvent
from transettle.db.session import get_db_session


@pytest.fixture
def db_session():
    return Mock(spec=Session)


@pytest.fixture
def client(db_session):
    def override_get_db_session():
        yield db_session

    previous_override = app.dependency_overrides.get(get_db_session)
    previous_auth_override = app.dependency_overrides.get(require_authenticated_user)
    previous_monitoring_override = app.dependency_overrides.get(
        require_monitoring_access
    )
    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[require_authenticated_user] = lambda: None
    app.dependency_overrides[require_monitoring_access] = lambda: None

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_override
        if previous_auth_override is None:
            app.dependency_overrides.pop(require_authenticated_user, None)
        else:
            app.dependency_overrides[require_authenticated_user] = previous_auth_override
        if previous_monitoring_override is None:
            app.dependency_overrides.pop(require_monitoring_access, None)
        else:
            app.dependency_overrides[require_monitoring_access] = previous_monitoring_override


def prepare_event_ingestion(
    db_session,
    payment_id,
    current_status,
    latest_applied_timestamp,
):
    payment = Payment(payment_id=payment_id, status=current_status)
    event_id = uuid4()
    db_session.scalar.side_effect = [
        None,
        payment,
        None,
        latest_applied_timestamp,
    ]

    def refresh_event(event):
        event.event_id = event_id
        event.received_at = datetime.now(UTC)

    db_session.refresh.side_effect = refresh_event
    return payment, event_id


def test_read_schemas_normalize_database_timestamps_to_utc():
    local_timezone = timezone(timedelta(hours=5, minutes=30))
    local_timestamp = datetime(2026, 12, 16, 15, 30, tzinfo=local_timezone)
    payment = Payment(
        payment_id=uuid4(),
        amount_paise=100,
        currency="INR",
        payer_id="payer-1",
        payee_id="payee-1",
        status=PaymentStatus.INITIATED,
        created_at=local_timestamp,
        updated_at=local_timestamp,
    )
    event = PaymentEvent(
        event_id=uuid4(),
        payment_id=payment.payment_id,
        event_type=PaymentEventType.PAYMENT_INITIATED,
        event_timestamp=local_timestamp,
        received_at=local_timestamp,
        source="test",
        idempotency_key="utc-test",
        payload={},
        processing_status=EventProcessingStatus.APPLIED,
    )

    payment_response = PaymentRead.model_validate(payment)
    event_response = PaymentEventRead.model_validate(event)

    assert payment_response.created_at.utcoffset() == timedelta(0)
    assert payment_response.updated_at.utcoffset() == timedelta(0)
    assert event_response.event_timestamp.utcoffset() == timedelta(0)
    assert event_response.received_at.utcoffset() == timedelta(0)


def test_health_endpoint_returns_healthy_status():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "application": "Transettle",
        "environment": "development",
    }


def test_application_shutdown_disposes_database_engine(monkeypatch):
    dispose = Mock()
    monkeypatch.setattr(engine, "dispose", dispose)

    with TestClient(app):
        pass

    dispose.assert_called_once_with()


def test_health_endpoint_echoes_request_id():
    with TestClient(app) as client:
        response = client.get(
            "/health",
            headers={"X-Request-ID": "synthetic-request-123"},
        )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "synthetic-request-123"


def test_health_endpoint_generates_request_id():
    with TestClient(app) as client:
        response = client.get("/health")

    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 36


def test_readiness_endpoint_returns_ready_when_database_is_available(
    client,
    db_session,
):
    db_session.execute.return_value.scalar_one.return_value = 1

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "available",
    }


def test_readiness_endpoint_returns_unavailable_when_database_fails(
    client,
    db_session,
):
    db_session.execute.side_effect = OperationalError(
        "SELECT 1",
        {},
        Exception("database unavailable"),
    )

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Database is unavailable",
    }


def test_metrics_endpoint_returns_prometheus_payload(client):
    application_metrics.reset()

    client.get("/health")
    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "transettle_process_uptime_seconds" in response.text
    assert "transettle_database_ready" in response.text
    assert "transettle_http_requests_total" in response.text


def test_observability_summary_is_structured(client):
    application_metrics.reset()

    client.get("/health")
    response = client.get("/observability")

    assert response.status_code == 200
    payload = response.json()
    assert "uptime_seconds" in payload
    assert "database_ready" in payload
    assert "requests" in payload
    assert "latency" in payload


def test_metrics_latency_buckets_do_not_double_count():
    application_metrics.reset()
    application_metrics.observe_request(
        method="GET",
        route="/test",
        status_code=200,
        duration_seconds=0.016,
    )

    snapshot = application_metrics.snapshot()
    latency = snapshot["latency"][0]

    assert latency["buckets"]["0.05"] == 1
    assert latency["buckets"]["0.1"] == 1


def test_api_documentation_is_available():
    with TestClient(app) as client:
        response = client.get("/docs")

    assert response.status_code == 200


def test_create_payment_returns_created_payment(client, db_session):
    payment_id = uuid4()
    created_at = datetime.now(UTC)

    def flush_payment():
        db_session.add.call_args_list[0].args[0].payment_id = payment_id

    def refresh_payment(payment):
        payment.payment_id = payment_id
        payment.created_at = created_at
        payment.updated_at = created_at

    db_session.flush.side_effect = flush_payment
    db_session.refresh.side_effect = refresh_payment

    response = client.post(
        "/payments",
        json={
            "amount_paise": 12500,
            "payer_id": "payer-1",
            "payee_id": "payee-1",
        },
    )

    assert response.status_code == 201
    response_data = response.json()
    assert response_data.keys() == {
        "payment_id",
        "amount_paise",
        "currency",
        "payer_id",
        "payee_id",
        "status",
        "created_at",
        "updated_at",
    }
    assert response_data["payment_id"] == str(payment_id)
    assert response_data["amount_paise"] == 12500
    assert response_data["currency"] == "INR"
    assert response_data["payer_id"] == "payer-1"
    assert response_data["payee_id"] == "payee-1"
    assert response_data["status"] == PaymentStatus.INITIATED.value
    assert datetime.fromisoformat(
        response_data["created_at"].replace("Z", "+00:00")
    ) == created_at
    assert datetime.fromisoformat(
        response_data["updated_at"].replace("Z", "+00:00")
    ) == created_at
    payment, initial_event = [
        call.args[0] for call in db_session.add.call_args_list
    ]
    assert isinstance(payment, Payment)
    assert payment.status == PaymentStatus.INITIATED
    assert isinstance(initial_event, PaymentEvent)
    assert initial_event.payment_id == payment_id
    assert initial_event.event_type == PaymentEventType.PAYMENT_INITIATED
    assert initial_event.event_timestamp.tzinfo is not None
    assert initial_event.idempotency_key == f"payment-created:{payment_id}"
    assert initial_event.processing_status == EventProcessingStatus.APPLIED
    assert initial_event.processing_reason is None
    db_session.flush.assert_called_once()
    db_session.commit.assert_called_once()


def test_create_payment_is_idempotent_for_same_request(client, db_session):
    payment_id = uuid4()
    created_at = datetime.now(UTC)
    existing = Payment(
        payment_id=payment_id,
        amount_paise=12500,
        currency="INR",
        payer_id="payer-1",
        payee_id="payee-1",
        status=PaymentStatus.INITIATED,
        idempotency_key="payment-key-1",
        created_at=created_at,
        updated_at=created_at,
    )
    db_session.scalar.return_value = existing

    response = client.post(
        "/payments",
        headers={"Idempotency-Key": "payment-key-1"},
        json={
            "amount_paise": 12500,
            "payer_id": "payer-1",
            "payee_id": "payee-1",
        },
    )

    assert response.status_code == 200
    assert response.json()["payment_id"] == str(payment_id)
    db_session.add.assert_not_called()
    db_session.commit.assert_not_called()


def test_create_payment_rejects_reused_key_for_different_request(
    client,
    db_session,
):
    existing = Payment(
        payment_id=uuid4(),
        amount_paise=12500,
        currency="INR",
        payer_id="payer-1",
        payee_id="payee-1",
        status=PaymentStatus.INITIATED,
        idempotency_key="payment-key-1",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    db_session.scalar.return_value = existing

    response = client.post(
        "/payments",
        headers={"Idempotency-Key": "payment-key-1"},
        json={
            "amount_paise": 25000,
            "payer_id": "payer-1",
            "payee_id": "payee-1",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Idempotency key was already used for a different payment."
    )
    db_session.add.assert_not_called()
    db_session.commit.assert_not_called()


@pytest.mark.parametrize(
    "payment_data",
    [
        {"amount_paise": 0, "payer_id": "payer-1", "payee_id": "payee-1"},
        {"amount_paise": 1, "currency": "IN", "payer_id": "payer-1", "payee_id": "payee-1"},
        {"amount_paise": 1, "payer_id": "", "payee_id": "payee-1"},
    ],
)
def test_create_payment_rejects_invalid_data(client, db_session, payment_data):
    response = client.post("/payments", json=payment_data)

    assert response.status_code == 422
    db_session.add.assert_not_called()


def test_get_payment_returns_existing_payment(client, db_session):
    payment_id = uuid4()
    created_at = datetime.now(UTC)
    payment = Payment(
        payment_id=payment_id,
        amount_paise=12500,
        currency="INR",
        payer_id="payer-1",
        payee_id="payee-1",
        status=PaymentStatus.INITIATED,
        created_at=created_at,
        updated_at=created_at,
    )
    db_session.get.return_value = payment

    response = client.get(f"/payments/{payment_id}")

    assert response.status_code == 200
    assert response.json()["payment_id"] == str(payment_id)
    assert response.json()["amount_paise"] == 12500
    db_session.get.assert_called_once_with(Payment, payment_id)


def test_get_payment_returns_not_found(client, db_session):
    payment_id = uuid4()
    db_session.get.return_value = None

    response = client.get(f"/payments/{payment_id}")

    assert response.status_code == 404
    assert response.json()["detail"] == "Payment not found"


def test_get_payment_reconciliation_summary(client, db_session):
    payment_id = uuid4()
    latest_applied = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    latest_received = datetime(2026, 12, 26, 12, 5, tzinfo=UTC)
    payment = Payment(
        payment_id=payment_id,
        amount_paise=12500,
        currency="INR",
        payer_id="payer-1",
        payee_id="payee-1",
        status=PaymentStatus.SUCCESS,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    db_session.get.return_value = payment

    counts_result = Mock()
    counts_result.all.return_value = [
        (EventProcessingStatus.APPLIED, 3),
        (EventProcessingStatus.NO_OP, 1),
        (EventProcessingStatus.DEFERRED, 1),
        (EventProcessingStatus.REJECTED, 1),
    ]
    latest_applied_result = Mock()
    latest_applied_result.scalar_one_or_none.return_value = latest_applied
    latest_received_result = Mock()
    latest_received_result.scalar_one_or_none.return_value = latest_received
    db_session.execute.side_effect = [
        counts_result,
        latest_applied_result,
        latest_received_result,
    ]

    response = client.get(f"/payments/{payment_id}/reconciliation")

    assert response.status_code == 200
    payload = response.json()
    assert payload["payment_id"] == str(payment_id)
    assert payload["current_status"] == "success"
    assert payload["total_events"] == 6
    assert payload["applied"] == 3
    assert payload["no_op"] == 1
    assert payload["deferred"] == 1
    assert payload["rejected"] == 1
    assert payload["reconciliation_required"] is True
    assert payload["is_clean"] is False
    assert payload["latest_applied_event_timestamp"] == "2026-12-26T12:00:00Z"
    assert payload["latest_received_at"] == "2026-12-26T12:05:00Z"


def test_get_payment_reconciliation_returns_not_found(client, db_session):
    payment_id = uuid4()
    db_session.get.return_value = None

    response = client.get(f"/payments/{payment_id}/reconciliation")

    assert response.status_code == 404
    assert response.json()["detail"] == "Payment not found"


def test_get_payment_rejects_invalid_id(client, db_session):
    response = client.get("/payments/not-a-uuid")

    assert response.status_code == 422
    db_session.get.assert_not_called()


def test_create_payment_event_persists_event_and_normalizes_timestamp(
    client,
    db_session,
):
    payment_id = uuid4()
    event_id = uuid4()
    event_timestamp = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    received_at = datetime.now(UTC)
    payment = Payment(payment_id=payment_id, status=PaymentStatus.INITIATED)
    db_session.scalar.side_effect = [None, payment, None, None]

    def refresh_event(event):
        event.event_id = event_id
        event.received_at = received_at

    db_session.refresh.side_effect = refresh_event

    response = client.post(
        f"/payments/{payment_id}/events",
        headers={"Idempotency-Key": "event-001"},
        json={
            "event_type": "payment_pending",
            "event_timestamp": "2026-12-16T15:30:00+05:30",
            "source": "test",
            "payload": {"attempt": 1},
        },
    )

    assert response.status_code == 201
    response_data = response.json()
    assert response_data["event_id"] == str(event_id)
    assert response_data["payment_id"] == str(payment_id)
    assert response_data["event_type"] == PaymentEventType.PAYMENT_PENDING.value
    assert response_data["event_timestamp"] == "2026-12-16T10:00:00Z"
    assert response_data["source"] == "test"
    assert response_data["idempotency_key"] == "event-001"
    assert response_data["payload"] == {"attempt": 1}
    assert response_data["processing_status"] == EventProcessingStatus.APPLIED.value
    assert response_data["processing_reason"] is None
    event = db_session.add.call_args.args[0]
    assert isinstance(event, PaymentEvent)
    assert event.event_timestamp == event_timestamp
    assert event.processing_status == EventProcessingStatus.APPLIED
    assert payment.status == PaymentStatus.PENDING
    db_session.commit.assert_called_once()


def test_create_payment_event_returns_no_op_disposition(client, db_session):
    payment_id = uuid4()
    event_timestamp = datetime.now(UTC)
    payment, _ = prepare_event_ingestion(
        db_session,
        payment_id,
        PaymentStatus.INITIATED,
        None,
    )

    response = client.post(
        f"/payments/{payment_id}/events",
        headers={"Idempotency-Key": "event-no-op"},
        json={
            "event_type": "payment_initiated",
            "event_timestamp": event_timestamp.isoformat(),
            "source": "test",
        },
    )

    assert response.status_code == 201
    assert response.json()["processing_status"] == EventProcessingStatus.NO_OP.value
    assert response.json()["processing_reason"] is None
    assert payment.status == PaymentStatus.INITIATED
    assert db_session.add.call_args.args[0].processing_status == EventProcessingStatus.NO_OP
    db_session.commit.assert_called_once()


def test_create_payment_event_returns_deferred_disposition(client, db_session):
    payment_id = uuid4()
    latest_applied_timestamp = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    event_timestamp = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
    payment, _ = prepare_event_ingestion(
        db_session,
        payment_id,
        PaymentStatus.SUCCESS,
        latest_applied_timestamp,
    )

    response = client.post(
        f"/payments/{payment_id}/events",
        headers={"Idempotency-Key": "event-deferred"},
        json={
            "event_type": "payment_pending",
            "event_timestamp": event_timestamp.isoformat(),
            "source": "test",
        },
    )

    assert response.status_code == 202
    assert response.json()["processing_status"] == EventProcessingStatus.DEFERRED.value
    assert response.json()["processing_reason"] is not None
    assert payment.status == PaymentStatus.SUCCESS
    assert db_session.add.call_args.args[0].processing_status == EventProcessingStatus.DEFERRED
    db_session.commit.assert_called_once()


def test_create_payment_event_returns_rejected_disposition(client, db_session):
    payment_id = uuid4()
    latest_applied_timestamp = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
    event_timestamp = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    payment, _ = prepare_event_ingestion(
        db_session,
        payment_id,
        PaymentStatus.SUCCESS,
        latest_applied_timestamp,
    )

    response = client.post(
        f"/payments/{payment_id}/events",
        headers={"Idempotency-Key": "event-rejected"},
        json={
            "event_type": "payment_failed",
            "event_timestamp": event_timestamp.isoformat(),
            "source": "test",
        },
    )

    assert response.status_code == 201
    assert response.json()["processing_status"] == EventProcessingStatus.REJECTED.value
    assert response.json()["processing_reason"] is not None
    assert payment.status == PaymentStatus.SUCCESS
    assert db_session.add.call_args.args[0].processing_status == EventProcessingStatus.REJECTED
    db_session.commit.assert_called_once()


def test_create_payment_event_is_idempotent_for_same_request(client, db_session):
    payment_id = uuid4()
    event_timestamp = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    existing_event = PaymentEvent(
        event_id=uuid4(),
        payment_id=payment_id,
        event_type=PaymentEventType.PAYMENT_PENDING,
        event_timestamp=event_timestamp,
        received_at=event_timestamp,
        source="test",
        idempotency_key="event-001",
        payload={"attempt": 1},
        processing_status=EventProcessingStatus.APPLIED,
    )
    db_session.get.return_value = object()
    db_session.scalar.return_value = existing_event

    response = client.post(
        f"/payments/{payment_id}/events",
        headers={"Idempotency-Key": "event-001"},
        json={
            "event_type": "payment_pending",
            "event_timestamp": event_timestamp.isoformat(),
            "source": "test",
            "payload": {"attempt": 1},
        },
    )

    assert response.status_code == 200
    assert response.json()["event_id"] == str(existing_event.event_id)
    assert response.json()["processing_status"] == EventProcessingStatus.APPLIED.value
    db_session.add.assert_not_called()
    db_session.commit.assert_not_called()


def test_create_payment_event_rejects_reused_key_for_different_event(
    client,
    db_session,
):
    payment_id = uuid4()
    event_timestamp = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    existing_event = PaymentEvent(
        event_id=uuid4(),
        payment_id=payment_id,
        event_type=PaymentEventType.PAYMENT_PENDING,
        event_timestamp=event_timestamp,
        received_at=event_timestamp,
        source="test",
        idempotency_key="event-001",
        payload={},
        processing_status=EventProcessingStatus.APPLIED,
    )
    db_session.get.return_value = object()
    db_session.scalar.return_value = existing_event

    response = client.post(
        f"/payments/{payment_id}/events",
        headers={"Idempotency-Key": "event-001"},
        json={
            "event_type": "payment_succeeded",
            "event_timestamp": event_timestamp.isoformat(),
            "source": "test",
            "payload": {},
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Idempotency key was already used for a different event."
    )
    db_session.add.assert_not_called()


def test_create_payment_event_recovers_concurrent_duplicate(client, db_session):
    payment_id = uuid4()
    event_timestamp = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    existing_event = PaymentEvent(
        event_id=uuid4(),
        payment_id=payment_id,
        event_type=PaymentEventType.PAYMENT_PENDING,
        event_timestamp=event_timestamp,
        received_at=event_timestamp,
        source="test",
        idempotency_key="event-001",
        payload={"attempt": 1},
        processing_status=EventProcessingStatus.APPLIED,
    )
    payment = Payment(payment_id=payment_id, status=PaymentStatus.INITIATED)
    db_session.scalar.side_effect = [None, payment, None, None, existing_event]
    db_session.commit.side_effect = IntegrityError(
        "insert payment event",
        {},
        Exception("duplicate idempotency key"),
    )

    response = client.post(
        f"/payments/{payment_id}/events",
        headers={"Idempotency-Key": "event-001"},
        json={
            "event_type": "payment_pending",
            "event_timestamp": event_timestamp.isoformat(),
            "source": "test",
            "payload": {"attempt": 1},
        },
    )

    assert response.status_code == 200
    assert response.json()["event_id"] == str(existing_event.event_id)
    db_session.rollback.assert_called_once()


def test_create_payment_event_requires_timezone_aware_timestamp(client, db_session):
    response = client.post(
        f"/payments/{uuid4()}/events",
        headers={"Idempotency-Key": "event-001"},
        json={
            "event_type": "payment_pending",
            "event_timestamp": "2026-12-16T10:00:00",
            "source": "test",
        },
    )

    assert response.status_code == 422
    db_session.get.assert_not_called()


def test_create_payment_event_rejects_unknown_payment(client, db_session):
    db_session.scalar.side_effect = [None, None]

    response = client.post(
        f"/payments/{uuid4()}/events",
        headers={"Idempotency-Key": "event-001"},
        json={
            "event_type": "payment_pending",
            "event_timestamp": datetime.now(UTC).isoformat(),
            "source": "test",
        },
    )

    assert response.status_code == 404
    assert db_session.scalar.call_count == 2


def test_list_payment_events_returns_chronological_page(client, db_session):
    payment_id = uuid4()
    first_timestamp = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    later_timestamp = datetime(2026, 12, 16, 11, 0, tzinfo=UTC)
    events = [
        PaymentEvent(
            event_id=uuid4(),
            payment_id=payment_id,
            event_type=PaymentEventType.PAYMENT_PENDING,
            event_timestamp=first_timestamp,
            received_at=first_timestamp,
            source="test",
            idempotency_key="event-001",
            payload={},
            processing_status=EventProcessingStatus.APPLIED,
        ),
        PaymentEvent(
            event_id=uuid4(),
            payment_id=payment_id,
            event_type=PaymentEventType.PAYMENT_SUCCEEDED,
            event_timestamp=later_timestamp,
            received_at=later_timestamp,
            source="test",
            idempotency_key="event-002",
            payload={},
            processing_status=EventProcessingStatus.APPLIED,
        ),
    ]
    db_session.get.return_value = object()
    db_session.scalars.return_value.all.return_value = events

    response = client.get(
        f"/payments/{payment_id}/events",
        params={"limit": 2, "offset": 1},
    )

    assert response.status_code == 200
    assert [event["event_id"] for event in response.json()] == [
        str(event.event_id) for event in events
    ]
    assert db_session.scalars.called


def test_list_payment_events_rejects_unknown_payment(client, db_session):
    db_session.get.return_value = None

    response = client.get(f"/payments/{uuid4()}/events")

    assert response.status_code == 404
    db_session.scalars.assert_not_called()


@pytest.mark.parametrize("limit", [0, 501])
def test_list_payment_events_validates_limit(client, db_session, limit):
    response = client.get(f"/payments/{uuid4()}/events", params={"limit": limit})

    assert response.status_code == 422
    db_session.get.assert_not_called()