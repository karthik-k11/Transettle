import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from transettle.synthetic.envelope import (
    SyntheticEventDeliveryEnvelope,
    SyntheticPaymentEnvelope,
)


class RunValidationError(ValueError):
    """Raised when a synthetic run is incomplete or inconsistent."""


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                raise RunValidationError(
                    f"{path.name} contains a blank line at line {line_number}"
                )
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise RunValidationError(
                    f"Invalid JSON in {path.name} at line {line_number}"
                ) from error
            if not isinstance(record, dict):
                raise RunValidationError(
                    f"{path.name} line {line_number} is not a JSON object"
                )
            records.append(record)
    return records


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_synthetic_run(run_dir: str | Path) -> dict[str, Any]:
    """Validate layout, hashes, counts, and envelope records for a run."""

    directory = Path(run_dir)
    manifest_path = directory / "manifest.json"
    payments_path = directory / "payments.jsonl"
    events_path = directory / "events.jsonl"

    if not directory.is_dir():
        raise RunValidationError(f"Run directory does not exist: {directory}")
    for required in (manifest_path, payments_path, events_path):
        if not required.is_file():
            raise RunValidationError(f"Missing required run file: {required.name}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RunValidationError("manifest.json is not valid JSON") from error
    if not isinstance(manifest, dict):
        raise RunValidationError("manifest.json must contain a JSON object")

    for filename in ("payments.jsonl", "events.jsonl"):
        path = directory / filename
        declared = manifest.get("files", {}).get(filename, {}).get("sha256")
        if declared != _sha256(path):
            raise RunValidationError(f"SHA-256 mismatch for {filename}")

    payment_records = _read_jsonl(payments_path)
    event_records = _read_jsonl(events_path)

    try:
        for record in payment_records:
            SyntheticPaymentEnvelope.model_validate(record)
        for record in event_records:
            SyntheticEventDeliveryEnvelope.model_validate(record)
    except ValidationError as error:
        raise RunValidationError("A run envelope failed validation") from error

    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        raise RunValidationError("manifest.json has no valid counts object")
    if counts.get("payments") != len(payment_records):
        raise RunValidationError("Payment count does not match payments.jsonl")
    if counts.get("total_event_delivery_records") != len(event_records):
        raise RunValidationError(
            "Total event delivery count does not match events.jsonl"
        )

    unique_events = {
        record["event_id"]
        for record in event_records
    }
    if counts.get("original_unique_events") != len(unique_events):
        raise RunValidationError(
            "Original unique event count does not match events.jsonl"
        )
    if counts.get("duplicate_deliveries") != (
        len(event_records) - len(unique_events)
    ):
        raise RunValidationError(
            "Duplicate delivery count does not match events.jsonl"
        )

    invalid_path = directory / "invalid-events.jsonl"
    if invalid_path.exists():
        invalid_records = _read_jsonl(invalid_path)
        invalid_count = manifest.get("counts", {}).get("invalid_fixtures")
        if invalid_count != len(invalid_records):
            raise RunValidationError(
                "Invalid fixture count does not match invalid-events.jsonl"
            )

    return manifest
