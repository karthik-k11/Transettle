from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from transettle.db.enums import PaymentEventType, PaymentStatus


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


class PaymentEventCreate(BaseModel):
    event_type: PaymentEventType
    event_timestamp: datetime
    source: str = Field(min_length=1, max_length=50)
    payload: dict = Field(default_factory=dict)

    @field_validator("event_timestamp")
    @classmethod
    def normalize_event_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("event_timestamp must include a timezone")
        return value.astimezone(UTC)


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
