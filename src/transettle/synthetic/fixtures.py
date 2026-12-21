from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from transettle.synthetic.config import GenerationConfig
from transettle.synthetic.ids import (
    derive_event_id,
    derive_idempotency_key,
    derive_payment_id,
)


@dataclass(frozen=True)
class LifecycleRejectedFixture:
    fixture_class: str
    target_endpoint: str
    headers: dict[str, str]
    body: dict[str, Any]
    raw_payment_id: UUID
    prerequisite_history: tuple[dict[str, Any], ...]
    expected_http_status: int
    expected_processing_status: str
    latest_applied_event_timestamp: datetime
    fixture_timestamp: datetime

    def as_record(self) -> dict[str, Any]:
        return {
            "fixture_class": self.fixture_class,
            "target_endpoint": self.target_endpoint,
            "headers": dict(self.headers),
            "body": dict(self.body),
            "raw_payment_id": str(self.raw_payment_id),
            "prerequisite_history": list(self.prerequisite_history),
            "expected_http_status": self.expected_http_status,
            "expected_processing_status": self.expected_processing_status,
            "latest_applied_event_timestamp": (
                self.latest_applied_event_timestamp.isoformat().replace("+00:00", "Z")
            ),
            "fixture_timestamp": self.fixture_timestamp.isoformat().replace("+00:00", "Z"),
        }


@dataclass(frozen=True)
class IdempotencyConflictFixture:
    fixture_class: str
    target_endpoint: str
    original_request: dict[str, Any]
    conflicting_request: dict[str, Any]
    differing_field: str
    expected_original_http_status: int
    expected_conflict_http_status: int
    expected_conflict_detail: str

    def as_record(self) -> dict[str, Any]:
        return {
            "fixture_class": self.fixture_class,
            "target_endpoint": self.target_endpoint,
            "original_request": dict(self.original_request),
            "conflicting_request": dict(self.conflicting_request),
            "differing_field": self.differing_field,
            "expected_original_http_status": self.expected_original_http_status,
            "expected_conflict_http_status": self.expected_conflict_http_status,
            "expected_conflict_detail": self.expected_conflict_detail,
        }


@dataclass(frozen=True)
class SchemaValidationFixture:
    fixture_class: str
    target_endpoint: str
    headers: dict[str, str]
    body: dict[str, Any]
    expected_http_status: int
    expected_persisted: bool
    failure_field: str

    def as_record(self) -> dict[str, Any]:
        return {
            "fixture_class": self.fixture_class,
            "target_endpoint": self.target_endpoint,
            "headers": dict(self.headers),
            "body": dict(self.body),
            "expected_http_status": self.expected_http_status,
            "expected_persisted": self.expected_persisted,
            "failure_field": self.failure_field,
        }


def _allocate_fixture_counts(config: GenerationConfig) -> dict[str, int]:
    distribution = config.invalid_distribution
    weights = {
        "lifecycle_rejected": distribution.lifecycle_rejected,
        "idempotency_conflict": distribution.idempotency_conflict,
        "schema_validation_failure": distribution.schema_validation_failure,
    }
    if sum(weights.values()) == 0:
        return {name: 0 for name in weights}

    exact = {
        name: config.invalid_count * weight / 100
        for name, weight in weights.items()
    }
    counts = {name: int(exact[name]) for name in weights}
    remaining = config.invalid_count - sum(counts.values())
    for name in sorted(weights, key=lambda item: (-(exact[item] - counts[item]), item)):
        if remaining == 0:
            break
        counts[name] += 1
        remaining -= 1
    return counts


def generate_invalid_fixtures(
    config: GenerationConfig,
    *,
    run_id: UUID,
) -> tuple[dict[str, Any], ...]:
    """Generate deterministic invalid fixture records."""

    if not config.invalid_fixtures_enabled:
        return ()

    records: list[dict[str, Any]] = []
    allocation = _allocate_fixture_counts(config)

    for index in range(allocation["lifecycle_rejected"]):
        payment_index = index + 1
        raw_payment_id = derive_payment_id(run_id, payment_index)
        pending_id = derive_event_id(raw_payment_id, 2, "payment_pending")
        success_id = derive_event_id(raw_payment_id, 3, "payment_succeeded")
        pending_timestamp = datetime(
            config.start.year,
            config.start.month,
            config.start.day,
            tzinfo=UTC,
        ) + timedelta(minutes=10)
        latest_applied_timestamp = pending_timestamp + timedelta(seconds=20)
        fixture_timestamp = latest_applied_timestamp + timedelta(seconds=1)
        key = derive_idempotency_key(run_id, payment_index, 4)

        prerequisite_history = (
            {
                "event_id": str(pending_id),
                "event_type": "payment_pending",
                "event_timestamp": pending_timestamp.isoformat().replace("+00:00", "Z"),
                "processing_status": "applied",
                "raw_payment_id": str(raw_payment_id),
            },
            {
                "event_id": str(success_id),
                "event_type": "payment_succeeded",
                "event_timestamp": latest_applied_timestamp.isoformat().replace("+00:00", "Z"),
                "processing_status": "applied",
                "raw_payment_id": str(raw_payment_id),
            },
        )
        fixture = LifecycleRejectedFixture(
            fixture_class="lifecycle_rejected",
            target_endpoint="POST /payments/{api_payment_id}/events",
            headers={"Idempotency-Key": key},
            body={
                "event_type": "payment_failed",
                "event_timestamp": fixture_timestamp.isoformat().replace("+00:00", "Z"),
                "source": "transettle.synthetic",
                "payload": {"fixture": "lifecycle_rejected"},
            },
            raw_payment_id=raw_payment_id,
            prerequisite_history=prerequisite_history,
            expected_http_status=201,
            expected_processing_status="rejected",
            latest_applied_event_timestamp=latest_applied_timestamp,
            fixture_timestamp=fixture_timestamp,
        )
        records.append(fixture.as_record())

    conflict_offset = allocation["lifecycle_rejected"]
    for index in range(allocation["idempotency_conflict"]):
        payment_index = conflict_offset + index + 1
        raw_payment_id = derive_payment_id(run_id, payment_index)
        timestamp = datetime(
            config.start.year,
            config.start.month,
            config.start.day,
            tzinfo=UTC,
        ) + timedelta(hours=1)
        key = f"synthetic:{run_id}:conflict:{index + 1:010d}"
        original_request = {
            "headers": {"Idempotency-Key": key},
            "body": {
                "event_type": "payment_pending",
                "event_timestamp": timestamp.isoformat().replace("+00:00", "Z"),
                "source": "transettle.synthetic",
                "payload": {"attempt": 1},
            },
        }
        conflicting_request = {
            "headers": {"Idempotency-Key": key},
            "body": {
                "event_type": "payment_pending",
                "event_timestamp": timestamp.isoformat().replace("+00:00", "Z"),
                "source": "transettle.synthetic",
                "payload": {"attempt": 2},
            },
        }
        fixture = IdempotencyConflictFixture(
            fixture_class="idempotency_conflict",
            target_endpoint="POST /payments/{api_payment_id}/events",
            original_request=original_request,
            conflicting_request=conflicting_request,
            differing_field="payload",
            expected_original_http_status=201,
            expected_conflict_http_status=409,
            expected_conflict_detail=(
                "Idempotency key was already used for a different event."
            ),
        )
        records.append(
            {
                **fixture.as_record(),
                "raw_payment_id": str(raw_payment_id),
                "prerequisite": {
                    "payment_creation": "POST /payments",
                    "original_request_must_be_submitted_first": True,
                },
            }
        )

    schema_offset = allocation["lifecycle_rejected"] + allocation["idempotency_conflict"]
    for index in range(allocation["schema_validation_failure"]):
        fixture_index = schema_offset + index + 1
        if index % 2 == 0:
            fixture = SchemaValidationFixture(
                fixture_class="schema_validation_failure",
                target_endpoint="POST /payments",
                headers={"Content-Type": "application/json"},
                body={
                    "amount_paise": 0,
                    "currency": "INR",
                    "payer_id": f"synthetic-payer-{fixture_index:06d}",
                    "payee_id": "synthetic-payee-000001",
                },
                expected_http_status=422,
                expected_persisted=False,
                failure_field="amount_paise",
            )
        else:
            fixture = SchemaValidationFixture(
                fixture_class="schema_validation_failure",
                target_endpoint="POST /payments/{api_payment_id}/events",
                headers={
                    "Content-Type": "application/json",
                    "Idempotency-Key": (
                        f"synthetic:{run_id}:schema:{fixture_index:010d}"
                    ),
                },
                body={
                    "event_type": "payment_pending",
                    "event_timestamp": "2026-12-17T08:10:00",
                    "source": "transettle.synthetic",
                    "payload": {},
                },
                expected_http_status=422,
                expected_persisted=False,
                failure_field="event_timestamp",
            )
        records.append(fixture.as_record())

    return tuple(records)
