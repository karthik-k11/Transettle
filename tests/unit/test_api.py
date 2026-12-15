
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from transettle.api.main import app
from transettle.db.enums import PaymentStatus
from transettle.db.models import Payment
from transettle.db.session import get_db_session


@pytest.fixture
def db_session():
    return Mock(spec=Session)


@pytest.fixture
def client(db_session):
    def override_get_db_session():
        yield db_session

    previous_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = override_get_db_session

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_override


def test_health_endpoint_returns_healthy_status():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "application": "Transettle",
        "environment": "development",
    }


def test_api_documentation_is_available():
    with TestClient(app) as client:
        response = client.get("/docs")

    assert response.status_code == 200


def test_create_payment_returns_created_payment(client, db_session):
    payment_id = uuid4()
    created_at = datetime.now(UTC)

    def refresh_payment(payment):
        payment.payment_id = payment_id
        payment.created_at = created_at
        payment.updated_at = created_at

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
    payment = db_session.add.call_args.args[0]
    assert isinstance(payment, Payment)
    assert payment.status == PaymentStatus.INITIATED
    db_session.commit.assert_called_once()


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


def test_get_payment_rejects_invalid_id(client, db_session):
    response = client.get("/payments/not-a-uuid")

    assert response.status_code == 422
    db_session.get.assert_not_called()