import hashlib
import uuid
from uuid import UUID

from transettle.synthetic.config import GenerationConfig, canonical_json

RUN_NAMESPACE = uuid.UUID("f95f1b47-94d4-54a7-aab3-691bf6eb7b9d")


def derive_run_id(config: GenerationConfig) -> UUID:
    """Derive a run ID from canonical validated generation configuration."""

    canonical_hash = hashlib.sha256(canonical_json(config).encode("utf-8")).hexdigest()
    return uuid.uuid5(RUN_NAMESPACE, canonical_hash)


def derive_payment_id(run_id: UUID, payment_index: int) -> UUID:
    """Derive a stable synthetic payment ID."""

    if isinstance(payment_index, bool) or not isinstance(payment_index, int):
        raise TypeError("payment_index must be a positive integer")
    if payment_index < 1:
        raise ValueError("payment_index must be positive")
    return uuid.uuid5(run_id, f"payment:{payment_index:010d}")


def derive_event_id(
    payment_id: UUID,
    event_sequence: int,
    event_type: str,
) -> UUID:
    """Derive event identity without occurrence timestamp or delivery metadata."""

    if isinstance(event_sequence, bool) or not isinstance(event_sequence, int):
        raise TypeError("event_sequence must be a positive integer")
    if event_sequence < 1:
        raise ValueError("event_sequence must be positive")
    if not isinstance(event_type, str) or not event_type.strip():
        raise ValueError("event_type must be a non-empty string")
    if event_type != event_type.strip():
        raise ValueError("event_type must not contain surrounding whitespace")
    return uuid.uuid5(
        payment_id,
        f"event:{event_sequence:010d}:{event_type}",
    )


def derive_idempotency_key(
    run_id: UUID,
    payment_index: int,
    event_sequence: int,
) -> str:
    """Derive an idempotency key within the database length constraint."""

    if isinstance(payment_index, bool) or not isinstance(payment_index, int):
        raise TypeError("payment_index must be a positive integer")
    if payment_index < 1:
        raise ValueError("payment_index must be positive")
    if isinstance(event_sequence, bool) or not isinstance(event_sequence, int):
        raise TypeError("event_sequence must be a positive integer")
    if event_sequence < 1:
        raise ValueError("event_sequence must be positive")

    key = (
        f"synthetic:{run_id}:payment:{payment_index:010d}:"
        f"event:{event_sequence:010d}"
    )
    if len(key) > 128:
        raise ValueError("idempotency key exceeds 128 characters")
    return key


def derive_delivery_record_id(
    event_id: UUID,
    delivery_sequence: int,
) -> UUID:
    """Derive a separate identity for one event delivery record."""

    if isinstance(delivery_sequence, bool) or not isinstance(delivery_sequence, int):
        raise TypeError("delivery_sequence must be a positive integer")
    if delivery_sequence < 1:
        raise ValueError("delivery_sequence must be positive")
    return uuid.uuid5(
        event_id,
        f"delivery:{delivery_sequence:010d}",
    )
