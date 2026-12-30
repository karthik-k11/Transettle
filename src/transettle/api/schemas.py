from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from transettle.db.enums import (
    EventProcessingStatus,
    PaymentEventType,
    PaymentStatus,
)

_USERNAME_PATTERN = r"^[a-z0-9][a-z0-9_.-]{2,63}$"


def _normalize_utc_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return value.astimezone(UTC)


class LoginRequest(BaseModel):
    username: str = Field(pattern=_USERNAME_PATTERN)
    password: str = Field(min_length=1, max_length=1024)

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        return value.strip().lower() if isinstance(value, str) else value


class AccessTokenRead(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class PaymentCreate(BaseModel):
    amount_paise: int = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    payer_id: str = Field(min_length=1, max_length=64)
    payee_id: str = Field(min_length=1, max_length=64)


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    payment_id: UUID
    amount_paise: int
    currency: str
    payer_id: str
    payee_id: str
    status: PaymentStatus
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def normalize_timestamps(cls, value: datetime) -> datetime:
        return _normalize_utc_timestamp(value)


class PaymentEventCreate(BaseModel):
    event_type: PaymentEventType
    event_timestamp: datetime
    source: str = Field(min_length=1, max_length=50)
    payload: dict = Field(default_factory=dict)

    @field_validator("event_timestamp")
    @classmethod
    def normalize_event_timestamp(cls, value: datetime) -> datetime:
        return _normalize_utc_timestamp(value)


class PaymentEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: UUID
    payment_id: UUID
    event_type: PaymentEventType
    event_timestamp: datetime
    received_at: datetime
    source: str
    idempotency_key: str
    payload: dict
    processing_status: EventProcessingStatus
    processing_reason: str | None

    @field_validator("event_timestamp", "received_at")
    @classmethod
    def normalize_timestamps(cls, value: datetime) -> datetime:
        return _normalize_utc_timestamp(value)


class PaymentReconciliationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    payment_id: UUID
    current_status: PaymentStatus
    total_events: int
    applied: int
    no_op: int
    deferred: int
    rejected: int
    latest_applied_event_timestamp: datetime | None
    latest_received_at: datetime | None
    reconciliation_required: bool
    is_clean: bool

    @field_validator(
        "latest_applied_event_timestamp",
        "latest_received_at",
    )
    @classmethod
    def normalize_optional_timestamps(
        cls,
        value: datetime | None,
    ) -> datetime | None:
        if value is None:
            return None
        return _normalize_utc_timestamp(value)


class SystemReconciliationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_payments: int
    payment_status_counts: dict[str, int]
    total_events: int
    event_disposition_counts: dict[str, int]
    reconciliation_required: bool
    latest_received_at: datetime | None

    @field_validator("latest_received_at")
    @classmethod
    def normalize_latest_received(
        cls,
        value: datetime | None,
    ) -> datetime | None:
        if value is None:
            return None
        return _normalize_utc_timestamp(value)
