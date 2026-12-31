from datetime import UTC, datetime
from unittest.mock import Mock

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from transettle.api.dependencies import require_authenticated_user
from transettle.api.main import app
from transettle.db.enums import EventProcessingStatus, PaymentStatus
from transettle.db.session import get_db_session
from transettle.services.system_reconciliation import (
    summarize_system_reconciliation,
)


def test_summarize_system_reconciliation():
    db = Mock(spec=Session)

    payment_result = Mock()
    payment_result.all.return_value = [
        (PaymentStatus.INITIATED, 2),
        (PaymentStatus.SUCCESS, 3),
        (PaymentStatus.FAILED, 1),
    ]

    event_result = Mock()
    event_result.all.return_value = [
        (EventProcessingStatus.APPLIED, 5),
        (EventProcessingStatus.DEFERRED, 2),
        (EventProcessingStatus.REJECTED, 1),
    ]

    latest_result = Mock()
    latest_result.scalar_one_or_none.return_value = datetime(
        2026,
        12,
        28,
        10,
        30,
        tzinfo=UTC,
    )
    db.execute.side_effect = [payment_result, event_result, latest_result]

    summary = summarize_system_reconciliation(db)

    assert summary.total_payments == 6
    assert summary.payment_status_counts["initiated"] == 2
    assert summary.payment_status_counts["success"] == 3
    assert summary.payment_status_counts["failed"] == 1
    assert summary.total_events == 8
    assert summary.event_disposition_counts["applied"] == 5
    assert summary.event_disposition_counts["deferred"] == 2
    assert summary.event_disposition_counts["rejected"] == 1
    assert summary.reconciliation_required is True
    assert summary.latest_received_at.tzinfo is UTC


def test_system_reconciliation_endpoint():
    db = Mock(spec=Session)
    db_session_override = app.dependency_overrides.get(get_db_session)
    auth_override = app.dependency_overrides.get(require_authenticated_user)

    def override_get_db_session():
        yield db

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[require_authenticated_user] = lambda: None
    try:
        payment_result = Mock()
        payment_result.all.return_value = [
            (PaymentStatus.INITIATED, 1),
        ]
        event_result = Mock()
        event_result.all.return_value = [
            (EventProcessingStatus.APPLIED, 1),
        ]
        latest_result = Mock()
        latest_result.scalar_one_or_none.return_value = datetime(
            2026,
            12,
            28,
            10,
            30,
            tzinfo=UTC,
        )
        db.execute.side_effect = [payment_result, event_result, latest_result]

        with TestClient(app) as client:
            response = client.get("/payments/reconciliation/summary")

        assert response.status_code == 200
        payload = response.json()
        assert payload["total_payments"] == 1
        assert payload["total_events"] == 1
        assert payload["payment_status_counts"]["initiated"] == 1
        assert payload["event_disposition_counts"]["applied"] == 1
        assert payload["reconciliation_required"] is False
        assert payload["latest_received_at"] == "2026-12-28T10:30:00Z"
    finally:
        if db_session_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = db_session_override
        if auth_override is None:
            app.dependency_overrides.pop(require_authenticated_user, None)
        else:
            app.dependency_overrides[require_authenticated_user] = auth_override
