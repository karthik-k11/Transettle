from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError

_password_hash = PasswordHash.recommended()
_ALGORITHM = "HS256"
_MINIMUM_SECRET_LENGTH = 32


class AuthenticationConfigurationError(RuntimeError):
    pass


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        return _password_hash.verify(password, hashed_password)
    except (HashVerificationError, UnknownHashError):
        return False


def _validate_secret(secret: str) -> None:
    if len(secret.encode("utf-8")) < _MINIMUM_SECRET_LENGTH:
        raise AuthenticationConfigurationError(
            "AUTH_SECRET_KEY must contain at least 32 UTF-8 bytes."
        )


def validate_auth_secret(secret: str) -> None:
    _validate_secret(secret)


def create_access_token(
    subject: UUID,
    *,
    secret: str,
    lifetime: timedelta,
) -> str:
    _validate_secret(secret)
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(subject),
            "iat": now,
            "exp": now + lifetime,
        },
        secret,
        algorithm=_ALGORITHM,
    )


def decode_access_token(token: str, *, secret: str) -> UUID | None:
    _validate_secret(secret)
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "iat", "exp"]},
        )
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, KeyError):
        return None
