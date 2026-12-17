from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from transettle.synthetic.config import (
    GenerationConfig,
    InvalidFixtureDistribution,
    ScenarioDistribution,
    canonical_json,
)
from transettle.synthetic.ids import (
    derive_delivery_record_id,
    derive_event_id,
    derive_idempotency_key,
    derive_payment_id,
    derive_run_id,
)


def valid_config(**overrides) -> GenerationConfig:
    values = {
        "seed": 2026,
        "start": datetime(2026, 12, 17, tzinfo=UTC),
        "end": datetime(2026, 12, 18, tzinfo=UTC),
    }
    values.update(overrides)
    return GenerationConfig(**values)


def test_valid_configuration_defaults():
    config = valid_config()

    assert config.payment_count == 100
    assert config.scenario_distribution.initiated_pending_success == 35
    assert config.scenario_distribution.initiated_success == 20
    assert config.scenario_distribution.pending_failed == 15
    assert config.scenario_distribution.success_reversed == 10
    assert config.scenario_distribution.success_refunded == 10
    assert config.scenario_distribution.initiated_reversed == 5
    assert config.scenario_distribution.failed_reversed == 5
    assert config.duplicate_rate == Decimal("0.05")
    assert config.out_of_order_rate == Decimal("0.05")
    assert config.invalid_fixtures_enabled is False
    assert config.invalid_count == 0
    assert config.generator_version == "1.0.0"
    assert config.schema_version == "1.0"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("start", datetime(2026, 12, 17)),
        ("end", datetime(2026, 12, 18)),
    ],
)
def test_naive_timestamps_are_rejected(field, value):
    values = {
        "seed": 1,
        "start": datetime(2026, 12, 17, tzinfo=UTC),
        "end": datetime(2026, 12, 18, tzinfo=UTC),
    }
    values[field] = value

    with pytest.raises(ValidationError):
        GenerationConfig(**values)


def test_timezone_offsets_are_normalized_to_utc():
    config = valid_config(
        start=datetime(
            2026,
            12,
            17,
            5,
            30,
            tzinfo=timezone(timedelta(hours=5, minutes=30)),
        ),
        end=datetime(
            2026,
            12,
            18,
            5,
            30,
            tzinfo=timezone(timedelta(hours=5, minutes=30)),
        ),
    )

    assert config.start.tzinfo is UTC
    assert config.end.tzinfo is UTC
    assert config.start == datetime(2026, 12, 17, tzinfo=UTC)
    assert canonical_json(config).find("2026-12-17T00:00:00Z") >= 0
    assert canonical_json(config).find("+05:30") == -1


def test_seed_start_and_end_are_required():
    with pytest.raises(ValidationError):
        GenerationConfig(
            start=datetime(2026, 12, 17, tzinfo=UTC),
            end=datetime(2026, 12, 18, tzinfo=UTC),
        )

    with pytest.raises(ValidationError):
        GenerationConfig(
            seed=1,
            end=datetime(2026, 12, 18, tzinfo=UTC),
        )

    with pytest.raises(ValidationError):
        GenerationConfig(
            seed=1,
            start=datetime(2026, 12, 17, tzinfo=UTC),
        )


@pytest.mark.parametrize("seed", [True, 1.5, "2026"])
def test_seed_must_be_an_integer_not_a_coercible_value(seed):
    with pytest.raises(ValidationError):
        valid_config(seed=seed)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (
            datetime(2026, 12, 18, tzinfo=UTC),
            datetime(2026, 12, 17, tzinfo=UTC),
        ),
        (
            datetime(2026, 12, 17, tzinfo=UTC),
            datetime(2026, 12, 17, tzinfo=UTC),
        ),
    ],
)
def test_end_must_be_after_start(start, end):
    with pytest.raises(ValidationError):
        valid_config(start=start, end=end)


def test_invalid_scenario_distribution_is_rejected():
    with pytest.raises(ValidationError):
        valid_config(
            scenario_distribution=ScenarioDistribution(
                initiated_pending_success=34,
                initiated_success=20,
                pending_failed=15,
                success_reversed=10,
                success_refunded=10,
                initiated_reversed=5,
                failed_reversed=5,
            )
        )


def test_invalid_fixture_distribution_must_sum_to_one_hundred_when_enabled():
    with pytest.raises(ValidationError):
        valid_config(
            invalid_fixtures_enabled=True,
            invalid_count=20,
            invalid_distribution=InvalidFixtureDistribution(
                lifecycle_rejected=34,
                idempotency_conflict=33,
                schema_validation_failure=32,
            ),
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("duplicate_rate", Decimal("-0.01")),
        ("duplicate_rate", Decimal("1.01")),
        ("out_of_order_rate", Decimal("-0.01")),
        ("out_of_order_rate", Decimal("1.01")),
        ("payment_count", 0),
    ],
)
def test_invalid_rates_and_count_are_rejected(field, value):
    with pytest.raises(ValidationError):
        valid_config(**{field: value})


def test_invalid_configuration_normalizes_consistently_when_disabled():
    config = valid_config(
        invalid_count=20,
        invalid_distribution=InvalidFixtureDistribution(
            lifecycle_rejected=40,
            idempotency_conflict=30,
            schema_validation_failure=30,
        ),
    )

    assert config.invalid_count == 0
    assert config.invalid_distribution.lifecycle_rejected == 0
    assert config.invalid_distribution.idempotency_conflict == 0
    assert config.invalid_distribution.schema_validation_failure == 0


def test_invalid_configuration_uses_absolute_count_when_enabled():
    config = valid_config(
        invalid_fixtures_enabled=True,
        invalid_count=20,
    )

    assert config.invalid_count == 20


@pytest.mark.parametrize("value", ["true", "false", 1, 0])
def test_invalid_fixtures_enabled_rejects_non_boolean_values(value):
    with pytest.raises(ValidationError):
        valid_config(invalid_fixtures_enabled=value)


def test_decimal_rates_canonicalize_exactly():
    low_precision = valid_config(
        duplicate_rate=Decimal("0.050"),
        out_of_order_rate=Decimal("0.0500"),
    )
    normal_precision = valid_config(
        duplicate_rate=Decimal("0.05"),
        out_of_order_rate=Decimal("0.05"),
    )
    high_precision = valid_config(
        duplicate_rate=Decimal("0.0500001"),
        out_of_order_rate=Decimal("0.05"),
    )

    assert canonical_json(low_precision) == canonical_json(normal_precision)
    assert canonical_json(low_precision) != canonical_json(high_precision)
    assert derive_run_id(low_precision) == derive_run_id(normal_precision)
    assert derive_run_id(low_precision) != derive_run_id(high_precision)


@pytest.mark.parametrize(
    ("function", "args"),
    [
        (derive_payment_id, (derive_run_id(valid_config()), True)),
        (derive_payment_id, (derive_run_id(valid_config()), 1.0)),
        (derive_payment_id, (derive_run_id(valid_config()), 0)),
        (
            derive_event_id,
            (derive_payment_id(derive_run_id(valid_config()), 1), True, "payment_pending"),
        ),
        (
            derive_event_id,
            (derive_payment_id(derive_run_id(valid_config()), 1), 1.0, "payment_pending"),
        ),
        (
            derive_event_id,
            (derive_payment_id(derive_run_id(valid_config()), 1), 1, " "),
        ),
        (
            derive_event_id,
            (derive_payment_id(derive_run_id(valid_config()), 1), 1, " payment_pending "),
        ),
        (
            derive_idempotency_key,
            (derive_run_id(valid_config()), True, 1),
        ),
        (
            derive_idempotency_key,
            (derive_run_id(valid_config()), 1, False),
        ),
        (
            derive_delivery_record_id,
            (
                derive_event_id(
                    derive_payment_id(derive_run_id(valid_config()), 1),
                    1,
                    "payment_pending",
                ),
                True,
            ),
        ),
    ],
)
def test_identity_arguments_are_strictly_validated(function, args):
    with pytest.raises((TypeError, ValueError)):
        function(*args)


@pytest.mark.parametrize(
    "overrides",
    [
        {"invalid_fixtures_enabled": True, "invalid_count": 0},
        {
            "invalid_fixtures_enabled": True,
            "invalid_distribution": InvalidFixtureDistribution(
                lifecycle_rejected=0,
                idempotency_conflict=0,
                schema_validation_failure=0,
            ),
        },
    ],
)
def test_enabled_invalid_configuration_requires_positive_settings(overrides):
    with pytest.raises(ValidationError):
        valid_config(**overrides)


def test_identical_configuration_is_deterministic():
    first = valid_config()
    second = valid_config()

    assert canonical_json(first) == canonical_json(second)
    assert derive_run_id(first) == derive_run_id(second)


@pytest.mark.parametrize(
    "overrides",
    [
        {"seed": 2027},
        {"payment_count": 101},
        {"start": datetime(2026, 12, 16, tzinfo=UTC)},
        {"end": datetime(2026, 12, 19, tzinfo=UTC)},
        {"duplicate_rate": Decimal("0.06")},
        {"out_of_order_rate": Decimal("0.06")},
        {"invalid_fixtures_enabled": True},
        {"invalid_fixtures_enabled": True, "invalid_count": 21},
        {"generator_version": "1.0.1"},
        {"schema_version": "1.1"},
        {
            "invalid_fixtures_enabled": True,
            "invalid_distribution": InvalidFixtureDistribution(
                lifecycle_rejected=40,
                idempotency_conflict=30,
                schema_validation_failure=30,
            )
        },
    ],
)
def test_output_affecting_setting_changes_run_id(overrides):
    base = valid_config()
    changed = valid_config(**overrides)

    assert derive_run_id(base) != derive_run_id(changed)


def test_scenario_distribution_change_changes_run_id():
    base = valid_config()
    changed = valid_config(
        scenario_distribution=ScenarioDistribution(
            initiated_pending_success=36,
            initiated_success=19,
            pending_failed=15,
            success_reversed=10,
            success_refunded=10,
            initiated_reversed=5,
            failed_reversed=5,
        )
    )

    assert derive_run_id(base) != derive_run_id(changed)


def test_disabled_invalid_settings_do_not_affect_run_id():
    base = valid_config()
    changed = valid_config(
        invalid_count=99,
        invalid_distribution=InvalidFixtureDistribution(
            lifecycle_rejected=40,
            idempotency_conflict=30,
            schema_validation_failure=30,
        ),
    )

    assert derive_run_id(base) == derive_run_id(changed)


def test_output_destination_does_not_affect_configuration_or_run_id():
    config = valid_config()

    assert "output" not in canonical_json(config)
    assert "destination" not in canonical_json(config)
    assert derive_run_id(config) == derive_run_id(valid_config())


def test_configuration_is_frozen():
    config = valid_config()

    with pytest.raises((TypeError, ValueError)):
        config.seed = 2027


def test_stable_ids_and_keys():
    config = valid_config()
    run_id = derive_run_id(config)
    payment_id = derive_payment_id(run_id, 1)
    event_id = derive_event_id(payment_id, 1, "payment_pending")

    assert derive_payment_id(run_id, 1) == payment_id
    assert derive_event_id(payment_id, 1, "payment_pending") == event_id
    assert len(derive_idempotency_key(run_id, 1, 1)) <= 128
    assert derive_delivery_record_id(event_id, 1) == (
        derive_delivery_record_id(event_id, 1)
    )


def test_event_identity_excludes_event_timestamp():
    config = valid_config()
    payment_id = derive_payment_id(derive_run_id(config), 1)

    event_id_1 = derive_event_id(payment_id, 3, "payment_succeeded")
    event_id_2 = derive_event_id(payment_id, 3, "payment_succeeded")

    assert event_id_1 == event_id_2


def test_duplicate_delivery_has_distinct_delivery_record_id():
    config = valid_config()
    payment_id = derive_payment_id(derive_run_id(config), 1)
    event_id = derive_event_id(payment_id, 2, "payment_pending")

    assert derive_delivery_record_id(event_id, 1) != (
        derive_delivery_record_id(event_id, 2)
    )
