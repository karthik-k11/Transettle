from collections.abc import Mapping
from datetime import UTC, datetime
from math import isfinite
from types import MappingProxyType
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)

from transettle.db.enums import PaymentEventType
from transettle.synthetic.config import GENERATOR_VERSION, SCHEMA_VERSION
from transettle.synthetic.scenarios import get_scenario

SCENARIO_NAMES = Literal[
    "initiated_pending_success",
    "initiated_success",
    "pending_failed",
    "success_reversed",
    "success_refunded",
    "initiated_reversed",
    "failed_reversed",
]


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return value.astimezone(UTC)


def _freeze_json_value(value: object) -> object:
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("payload floats must be finite")
        return value
    if isinstance(value, list):
        return tuple(_freeze_json_value(item) for item in value)
    if isinstance(value, Mapping):
        frozen: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("payload dictionary keys must be strings")
            frozen[key] = _freeze_json_value(item)
        return MappingProxyType(frozen)
    raise ValueError(
        "payload values must be null, booleans, strings, integers, "
        "finite floats, lists, or string-keyed dictionaries"
    )


def _to_json_value(value: object) -> object:
    if value is None or isinstance(value, (bool, str, int, float)):
        return value
    if isinstance(value, tuple):
        return [_to_json_value(item) for item in value]
    if isinstance(value, Mapping):
        return {
            key: _to_json_value(item)
            for key, item in sorted(value.items())
        }
    raise ValueError("payload contains a non-JSON value")


class SyntheticPaymentEnvelope(BaseModel):
    """Raw synthetic payment record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    generator_version: Literal["1.0.0"] = GENERATOR_VERSION
    record_type: Literal["payment"] = "payment"
    run_id: UUID
    payment_id: UUID
    scenario: SCENARIO_NAMES
    fixture_type: Literal["valid"] = "valid"
    amount_paise: StrictInt = Field(gt=0)
    currency: Literal["INR"] = "INR"
    payer_id: str = Field(pattern=r"^synthetic-payer-[0-9]{6}$")
    payee_id: str = Field(pattern=r"^synthetic-payee-[0-9]{6}$")
    created_timestamp: datetime
    generated_at: datetime

    @field_validator("created_timestamp", "generated_at")
    @classmethod
    def normalize_timestamps(cls, value: datetime) -> datetime:
        return _normalize_utc(value)


class SyntheticEventDeliveryEnvelope(BaseModel):
    """One raw delivery record for an original synthetic event."""

    model_config = ConfigDict(frozen=True, extra="forbid", validate_default=True)

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    generator_version: Literal["1.0.0"] = GENERATOR_VERSION
    record_type: Literal["payment_event"] = "payment_event"
    run_id: UUID
    payment_id: UUID
    event_id: UUID
    event_sequence: StrictInt = Field(gt=0)
    event_type: PaymentEventType
    event_timestamp: datetime
    source: str = Field(min_length=1, max_length=50)
    payload: Any = Field(default_factory=lambda: MappingProxyType({}))
    idempotency_key: str = Field(min_length=1, max_length=128)
    delivery_record_id: UUID
    delivery_order: StrictInt = Field(gt=0)
    generated_at: datetime
    scenario: SCENARIO_NAMES
    fixture_type: Literal["valid"] = "valid"

    @field_validator("source")
    @classmethod
    def validate_source(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source must not be whitespace-only")
        return value

    @field_validator("payload", mode="before")
    @classmethod
    def validate_payload(cls, value: object) -> Mapping[str, object]:
        if not isinstance(value, Mapping):
            raise ValueError("payload must be a string-keyed dictionary")
        frozen = _freeze_json_value(value)
        if not isinstance(frozen, Mapping):
            raise ValueError("payload must be a dictionary")
        return MappingProxyType(dict(frozen.items()))

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, value: PaymentEventType) -> PaymentEventType:
        if not isinstance(value, PaymentEventType):
            raise ValueError("event_type must be an approved payment event type")
        return value

    @field_validator("event_timestamp", "generated_at")
    @classmethod
    def normalize_timestamps(cls, value: datetime) -> datetime:
        return _normalize_utc(value)

    @model_validator(mode="after")
    def validate_scenario_event_position(
        self,
    ) -> "SyntheticEventDeliveryEnvelope":
        scenario = get_scenario(self.scenario)
        event_position = self.event_sequence - 1
        if event_position >= len(scenario.event_types):
            raise ValueError(
                "event_sequence is outside the declared scenario event sequence"
            )
        expected_event_type = scenario.event_types[event_position]
        if self.event_type != expected_event_type:
            raise ValueError(
                "event_type does not match the event at event_sequence "
                f"{self.event_sequence} in scenario {self.scenario}"
            )
        return self

    def to_json_payload(self) -> dict[str, object]:
        """Convert the immutable payload into ordinary JSON-compatible data."""

        converted = _to_json_value(self.payload)
        if not isinstance(converted, dict):
            raise ValueError("payload must be a dictionary")
        return converted
