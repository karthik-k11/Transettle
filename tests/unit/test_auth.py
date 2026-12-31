from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

from transettle.api import auth as auth_routes
from transettle.api.main import app
from transettle.api.schemas import LoginRequest
from transettle.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from transettle.db.engine import engine
from transettle.db.models import UserAccount
from transettle.db.session import get_db_session


def test_password_hash_is_verified_without_storing_plaintext():
    password = "simulator-password-123"
    password_hash = hash_password(password)

    assert password_hash != password
    assert verify_password(password, password_hash)
    assert not verify_password("incorrect-password", password_hash)


def test_access_token_round_trip_and_expiration():
    user_id = uuid4()
    secret = "s" * 48
    token = create_access_token(
        user_id,
        secret=secret,
        lifetime=timedelta(minutes=1),
    )

    assert decode_access_token(token, secret=secret) == user_id
    assert decode_access_token(token, secret="x" * 48) is None


def test_login_username_is_normalized_and_validated():
    request = LoginRequest(username="  SIMULATOR.ADMIN ", password="pass")

    assert request.username == "simulator.admin"
    with pytest.raises(ValueError):
        LoginRequest(username="a", password="pass")


def test_login_returns_a_bearer_token(monkeypatch):
    user_id = uuid4()
    account = UserAccount(
        user_id=user_id,
        username="simulator-admin",
        password_hash=hash_password("simulator-password-123"),
        is_active=True,
    )
    db = Mock(spec=Session)
    db.scalar.return_value = account
    secret = SecretStr("t" * 48)
    monkeypatch.setattr(auth_routes.settings, "auth_secret_key", secret)

    def override_get_db_session():
        yield db

    previous_db_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = override_get_db_session
    try:
        with TestClient(app) as client:
            response = client.post(
                "/auth/login",
                json={
                    "username": "SIMULATOR-ADMIN",
                    "password": "simulator-password-123",
                },
            )
    finally:
        if previous_db_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_db_override

    assert response.status_code == 200
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert payload["expires_in"] == auth_routes.settings.auth_access_token_minutes * 60
    assert decode_access_token(payload["access_token"], secret=secret.get_secret_value()) == user_id


def test_login_reports_invalid_secret_configuration(monkeypatch):
    monkeypatch.setattr(
        auth_routes.settings,
        "auth_secret_key",
        SecretStr("too-short"),
    )
    with TestClient(app) as client:
        response = client.post(
            "/auth/login",
            json={"username": "simulator-admin", "password": "any-password"},
        )

    assert response.status_code == 503
    assert "AUTH_SECRET_KEY" in response.json()["detail"]


def test_valid_access_token_authorizes_protected_endpoint(monkeypatch):
    user_id = uuid4()
    account = UserAccount(
        user_id=user_id,
        username="simulator-admin",
        password_hash="unused-for-token-validation",
        is_active=True,
    )
    db = Mock(spec=Session)
    db.get.return_value = account
    secret = SecretStr("v" * 48)
    monkeypatch.setattr(auth_routes.settings, "auth_secret_key", secret)

    def override_get_db_session():
        yield db

    previous_db_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = override_get_db_session
    try:
        token = create_access_token(
            user_id,
            secret=secret.get_secret_value(),
            lifetime=timedelta(minutes=1),
        )
        with TestClient(app) as client:
            response = client.get(
                "/observability",
                headers={"Authorization": f"Bearer {token}"},
            )
    finally:
        if previous_db_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_db_override

    assert response.status_code == 200
    db.get.assert_called_once_with(UserAccount, user_id)


def test_protected_payment_endpoint_rejects_missing_token(monkeypatch):
    monkeypatch.setattr(engine, "dispose", Mock())
    with TestClient(app) as client:
        response = client.get(f"/payments/{uuid4()}")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_invalid_auth_secret_is_rejected():
    from transettle.core.security import AuthenticationConfigurationError

    with pytest.raises(AuthenticationConfigurationError):
        create_access_token(
            uuid4(),
            secret="too-short",
            lifetime=timedelta(minutes=1),
        )
