from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from transettle.api.auth import _auth_secret
from transettle.core.config import get_settings
from transettle.core.security import (
    AuthenticationConfigurationError,
    decode_access_token,
)
from transettle.db.models import UserAccount
from transettle.db.session import get_db_session

_bearer_scheme = HTTPBearer(auto_error=False)
_settings = get_settings()


def require_authenticated_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(_bearer_scheme),
    ],
    db: Annotated[Session, Depends(get_db_session)],
) -> UserAccount:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        secret = _auth_secret()
        user_id = decode_access_token(credentials.credentials, secret=secret)
    except AuthenticationConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None

    account = db.get(UserAccount, user_id) if user_id is not None else None
    if account is None or not account.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return account


def require_monitoring_access(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(_bearer_scheme),
    ],
) -> None:
    if (
        credentials is not None
        and credentials.scheme.lower() == "bearer"
        and _settings.monitoring_secret_key is not None
    ):
        monitoring_key = _settings.monitoring_secret_key.get_secret_value()
        if len(monitoring_key) >= 32 and compare_digest(
            credentials.credentials,
            monitoring_key,
        ):
            return None

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Monitoring authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )
