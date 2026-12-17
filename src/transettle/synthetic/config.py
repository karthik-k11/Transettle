import json
from datetime import UTC, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

GENERATOR_VERSION = "1.0.0"
SCHEMA_VERSION = "1.0"


class ScenarioDistribution(BaseModel):
    """Approved lifecycle scenario percentages."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    initiated_pending_success: StrictInt = Field(default=35, ge=0)
    initiated_success: StrictInt = Field(default=20, ge=0)
    pending_failed: StrictInt = Field(default=15, ge=0)
    success_reversed: StrictInt = Field(default=10, ge=0)
    success_refunded: StrictInt = Field(default=10, ge=0)
    initiated_reversed: StrictInt = Field(default=5, ge=0)
    failed_reversed: StrictInt = Field(default=5, ge=0)

    @model_validator(mode="after")
    def validate_total(self) -> "ScenarioDistribution":
        total = sum(
            (
                self.initiated_pending_success,
                self.initiated_success,
                self.pending_failed,
                self.success_reversed,
                self.success_refunded,
                self.initiated_reversed,
                self.failed_reversed,
            )
        )
        if total != 100:
            raise ValueError("scenario distribution weights must sum to 100")
        return self


class InvalidFixtureDistribution(BaseModel):
    """Percentages used only when invalid fixtures are enabled."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lifecycle_rejected: StrictInt = Field(default=34, ge=0)
    idempotency_conflict: StrictInt = Field(default=33, ge=0)
    schema_validation_failure: StrictInt = Field(default=33, ge=0)

    @model_validator(mode="after")
    def validate_total(self) -> "InvalidFixtureDistribution":
        total = sum(
            (
                self.lifecycle_rejected,
                self.idempotency_conflict,
                self.schema_validation_failure,
            )
        )
        if total != 100 and total != 0:
            raise ValueError("invalid fixture distribution weights must sum to 100")
        return self


class GenerationConfig(BaseModel):
    """Immutable, validated configuration for one synthetic generation run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed: StrictInt
    start: datetime
    end: datetime
    payment_count: StrictInt = Field(default=100, ge=1)
    scenario_distribution: ScenarioDistribution = Field(
        default_factory=ScenarioDistribution
    )
    duplicate_rate: Decimal = Field(default=Decimal("0.05"), ge=0, le=1)
    out_of_order_rate: Decimal = Field(default=Decimal("0.05"), ge=0, le=1)
    invalid_fixtures_enabled: StrictBool = False
    invalid_count: StrictInt = Field(default=20, ge=0)
    invalid_distribution: InvalidFixtureDistribution = Field(
        default_factory=InvalidFixtureDistribution
    )
    generator_version: str = Field(default=GENERATOR_VERSION, min_length=1)
    schema_version: str = Field(default=SCHEMA_VERSION, min_length=1)

    @model_validator(mode="after")
    def normalize_and_validate(self) -> "GenerationConfig":
        if self.start.tzinfo is None or self.start.utcoffset() is None:
            raise ValueError("start must include a timezone")
        if self.end.tzinfo is None or self.end.utcoffset() is None:
            raise ValueError("end must include a timezone")

        normalized_start = self.start.astimezone(UTC)
        normalized_end = self.end.astimezone(UTC)
        if normalized_end <= normalized_start:
            raise ValueError("end must be after start")

        object.__setattr__(self, "start", normalized_start)
        object.__setattr__(self, "end", normalized_end)

        if not self.invalid_fixtures_enabled:
            object.__setattr__(self, "invalid_count", 0)
            object.__setattr__(
                self,
                "invalid_distribution",
                InvalidFixtureDistribution(
                    lifecycle_rejected=0,
                    idempotency_conflict=0,
                    schema_validation_failure=0,
                ),
            )
        elif (
            self.invalid_count < 1
            or sum(
                (
                    self.invalid_distribution.lifecycle_rejected,
                    self.invalid_distribution.idempotency_conflict,
                    self.invalid_distribution.schema_validation_failure,
                )
            )
            == 0
        ):
            raise ValueError(
                "enabled invalid fixtures require a positive count and distribution"
            )

        return self


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    normalized = value.astimezone(UTC)
    return normalized.isoformat().replace("+00:00", "Z")


def _stable_decimal(value: Decimal) -> str:
    """Serialize a Decimal exactly, without binary floating-point conversion."""

    fixed = format(value, "f")
    if "." in fixed:
        fixed = fixed.rstrip("0").rstrip(".")
    if fixed == "-0":
        return "0"
    return fixed


def canonical_config(config: GenerationConfig) -> dict[str, object]:
    """Return the canonical, validated output-affecting configuration."""

    return {
        "seed": config.seed,
        "payment_count": config.payment_count,
        "window_start": _utc_iso(config.start),
        "window_end": _utc_iso(config.end),
        "scenario_distribution": {
            "initiated_pending_success": (
                config.scenario_distribution.initiated_pending_success
            ),
            "initiated_success": config.scenario_distribution.initiated_success,
            "pending_failed": config.scenario_distribution.pending_failed,
            "success_reversed": config.scenario_distribution.success_reversed,
            "success_refunded": config.scenario_distribution.success_refunded,
            "initiated_reversed": config.scenario_distribution.initiated_reversed,
            "failed_reversed": config.scenario_distribution.failed_reversed,
        },
        "duplicate_rate": _stable_decimal(config.duplicate_rate),
        "out_of_order_rate": _stable_decimal(config.out_of_order_rate),
        "invalid_fixtures_enabled": config.invalid_fixtures_enabled,
        "invalid_count": config.invalid_count,
        "invalid_distribution": {
            "lifecycle_rejected": (
                config.invalid_distribution.lifecycle_rejected
            ),
            "idempotency_conflict": (
                config.invalid_distribution.idempotency_conflict
            ),
            "schema_validation_failure": (
                config.invalid_distribution.schema_validation_failure
            ),
        },
        "generator_version": config.generator_version,
        "schema_version": config.schema_version,
    }


def canonical_json(config: GenerationConfig) -> str:
    """Serialize canonical configuration deterministically."""

    return json.dumps(
        canonical_config(config),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
