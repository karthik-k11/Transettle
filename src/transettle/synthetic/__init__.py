"""Configuration and deterministic identity support for synthetic events."""

from transettle.synthetic.config import (
    GENERATOR_VERSION,
    SCHEMA_VERSION,
    GenerationConfig,
    InvalidFixtureDistribution,
    ScenarioDistribution,
    canonical_config,
    canonical_json,
)
from transettle.synthetic.ids import (
    derive_delivery_record_id,
    derive_event_id,
    derive_idempotency_key,
    derive_payment_id,
    derive_run_id,
)

__all__ = [
    "GENERATOR_VERSION",
    "SCHEMA_VERSION",
    "GenerationConfig",
    "InvalidFixtureDistribution",
    "ScenarioDistribution",
    "canonical_config",
    "canonical_json",
    "derive_delivery_record_id",
    "derive_event_id",
    "derive_idempotency_key",
    "derive_payment_id",
    "derive_run_id",
]
