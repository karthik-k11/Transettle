from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from transettle.api.schemas import AccessTokenRead, LoginRequest
from transettle.core.config import get_settings
from transettle.core.security import (
    AuthenticationConfigurationError,
    create_access_token,
    validate_auth_secret,
    verify_password,
)
from transettle.db.models import UserAccount
from transettle.db.session import get_db_session

router = APIRouter(prefix="/auth", tags=["Authentication"])
settings = get_settings()


def _auth_secret() -> str:
    if settings.auth_secret_key is None:
        raise AuthenticationConfigurationError(
            "Set AUTH_SECRET_KEY before using authenticated endpoints."
        )
    secret = settings.auth_secret_key.get_secret_value()
    validate_auth_secret(secret)
    return secret


@router.post("/login", response_model=AccessTokenRead)
def login(
    credentials: LoginRequest,
    db: Annotated[Session, Depends(get_db_session)],
) -> AccessTokenRead:
    try:
        secret = _auth_secret()
    except AuthenticationConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None

    account = db.scalar(
        select(UserAccount).where(UserAccount.username == credentials.username)
    )
    if (
        account is None
        or not account.is_active
        or not verify_password(credentials.password, account.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    lifetime = timedelta(minutes=settings.auth_access_token_minutes)
    token = create_access_token(
        account.user_id,
        secret=secret,
        lifetime=lifetime,
    )
    return AccessTokenRead(
        access_token=token,
        expires_in=int(lifetime.total_seconds()),
    )
