import json
from datetime import UTC, datetime
from pathlib import Path

from transettle.synthetic.config import GenerationConfig
from transettle.synthetic.fixtures import generate_invalid_fixtures
from transettle.synthetic.ids import derive_run_id
from transettle.synthetic.validation import (
    RunValidationError,
    validate_synthetic_run,
)
from transettle.synthetic.writer import write_synthetic_run


def valid_config(**overrides) -> GenerationConfig:
    values = {
        "seed": 2026,
        "start": datetime(2026, 12, 17, tzinfo=UTC),
        "end": datetime(2026, 12, 18, tzinfo=UTC),
        "payment_count": 5,
    }
    values.update(overrides)
    return GenerationConfig(**values)


def test_lifecycle_fixture_is_rejected_and_timestamp_is_newer(tmp_path: Path):
    config = valid_config(
        invalid_fixtures_enabled=True,
        invalid_count=1,
        invalid_distribution={
            "lifecycle_rejected": 100,
            "idempotency_conflict": 0,
            "schema_validation_failure": 0,
        },
    )
    run_id = derive_run_id(config)
    records = generate_invalid_fixtures(config, run_id=run_id)

    assert len(records) == 1
    fixture = records[0]
    assert fixture["fixture_class"] == "lifecycle_rejected"
    assert fixture["expected_processing_status"] == "rejected"
    assert fixture["fixture_timestamp"] > fixture["latest_applied_event_timestamp"]


def test_idempotency_conflict_fixture_changes_only_payload(tmp_path: Path):
    config = valid_config(
        invalid_fixtures_enabled=True,
        invalid_count=1,
        invalid_distribution={
            "lifecycle_rejected": 0,
            "idempotency_conflict": 100,
            "schema_validation_failure": 0,
        },
    )
    run_id = derive_run_id(config)
    fixture = generate_invalid_fixtures(config, run_id=run_id)[0]

    original = fixture["original_request"]
    conflicting = fixture["conflicting_request"]
    assert original["headers"] == conflicting["headers"]
    assert original["body"]["payload"]["attempt"] == 1
    assert conflicting["body"]["payload"]["attempt"] == 2
    assert fixture["expected_conflict_http_status"] == 409


def test_schema_fixtures_cover_payment_and_event_requests(tmp_path: Path):
    config = valid_config(
        invalid_fixtures_enabled=True,
        invalid_count=2,
        invalid_distribution={
            "lifecycle_rejected": 0,
            "idempotency_conflict": 0,
            "schema_validation_failure": 100,
        },
    )
    run_id = derive_run_id(config)
    records = generate_invalid_fixtures(config, run_id=run_id)

    assert records[0]["target_endpoint"] == "POST /payments"
    assert records[1]["target_endpoint"] == "POST /payments/{api_payment_id}/events"
    assert "Idempotency-Key" in records[1]["headers"]
    assert all(record["expected_persisted"] is False for record in records)


def test_invalid_run_file_and_manifest_hashes_validate(tmp_path: Path):
    config = valid_config(
        invalid_fixtures_enabled=True,
        invalid_count=20,
    )
    destination = write_synthetic_run(tmp_path, config=config)

    manifest = validate_synthetic_run(destination)
    assert manifest["counts"]["invalid_fixtures"] == 20

    invalid_path = destination / "invalid-events.jsonl"
    invalid_records = [
        json.loads(line)
        for line in invalid_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(invalid_records) == 20


def test_validation_detects_modified_event_hash(tmp_path: Path):
    config = valid_config()
    destination = write_synthetic_run(tmp_path, config=config)
    events_path = destination / "events.jsonl"
    events_path.write_text(events_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    try:
        validate_synthetic_run(destination)
    except RunValidationError:
        pass
    else:
        raise AssertionError("expected SHA-256 validation failure")
