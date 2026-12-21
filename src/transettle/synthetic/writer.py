import hashlib
import json
import os
import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from transettle.synthetic.config import canonical_config
from transettle.synthetic.envelope import (
    SyntheticEventDeliveryEnvelope,
    SyntheticPaymentEnvelope,
)
from transettle.synthetic.generator import (
    SyntheticGenerator,
    SyntheticPaymentRunItem,
)
from transettle.synthetic.ids import derive_run_id


class PublicationError(RuntimeError):
    """Raised when a synthetic run cannot be safely published."""


def _json_bytes(value: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _payment_record(payment: SyntheticPaymentEnvelope) -> dict[str, Any]:
    return payment.model_dump(mode="json")


def _event_record(event: SyntheticEventDeliveryEnvelope) -> dict[str, Any]:
    record = event.model_dump(mode="json", exclude={"payload"})
    record["payload"] = event.to_json_payload()
    return record


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _remove_directory(path: Path) -> None:
    if path.exists():
        if not path.is_dir():
            raise PublicationError(f"Expected directory at {path}")
        shutil.rmtree(path)


def _write_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> int:
    count = 0
    with path.open("wb") as file:
        for record in records:
            file.write(_json_bytes(record))
            count += 1
    return count


def _counts(items: Iterable[SyntheticPaymentRunItem]) -> tuple[int, int, int, int]:
    payment_count = 0
    unique_event_ids: set[str] = set()
    total_deliveries = 0

    for item in items:
        payment_count += 1
        for delivery in item.event_deliveries:
            unique_event_ids.add(str(delivery.event_id))
            total_deliveries += 1

    duplicate_deliveries = total_deliveries - len(unique_event_ids)
    return (
        payment_count,
        len(unique_event_ids),
        duplicate_deliveries,
        total_deliveries,
    )


def write_synthetic_run(
    output_root: str | Path,
    *,
    config,
    force: bool = False,
) -> Path:
    """Generate and atomically publish a complete synthetic run directory."""

    if config.invalid_fixtures_enabled:
        raise PublicationError(
            "Invalid fixture generation is not implemented in this stage."
        )

    run_id = derive_run_id(config)
    output_parent = Path(output_root)
    destination = output_parent / str(run_id)
    staging = output_parent / f".{run_id}.tmp"
    backup = output_parent / f".{run_id}.backup"

    if destination.exists() and not force:
        raise FileExistsError(f"Run directory already exists: {destination}")

    output_parent.mkdir(parents=True, exist_ok=True)
    _remove_directory(staging)
    _remove_directory(backup)
    staging.mkdir(parents=True)

    moved_existing = False
    try:
        items = SyntheticGenerator(config).iter_run()
        staging_payments = staging / "payments.jsonl"
        staging_events = staging / "events.jsonl"

        payment_count = 0
        unique_event_ids: set[str] = set()
        total_deliveries = 0

        with staging_payments.open("wb") as payments_file:
            with staging_events.open("wb") as events_file:
                for item in items:
                    payment_count += 1
                    payments_file.write(
                        _json_bytes(_payment_record(item.payment))
                    )
                    for delivery in item.event_deliveries:
                        unique_event_ids.add(str(delivery.event_id))
                        total_deliveries += 1
                        events_file.write(_json_bytes(_event_record(delivery)))

        manifest = {
            "schema_version": config.schema_version,
            "generator_version": config.generator_version,
            "run_id": str(run_id),
            "canonical_config": canonical_config(config),
            "counts": {
                "payments": payment_count,
                "original_unique_events": len(unique_event_ids),
                "duplicate_deliveries": (
                    total_deliveries - len(unique_event_ids)
                ),
                "total_event_delivery_records": total_deliveries,
            },
            "files": {
                "payments.jsonl": {
                    "sha256": _sha256(staging_payments),
                },
                "events.jsonl": {
                    "sha256": _sha256(staging_events),
                },
            },
        }
        manifest_path = staging / "manifest.json"
        manifest_path.write_bytes(
            (
                json.dumps(
                    manifest,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            ).encode("utf-8")
        )

        if not _sha256(staging_payments) == manifest["files"]["payments.jsonl"]["sha256"]:
            raise PublicationError("Payment file hash validation failed")
        if not _sha256(staging_events) == manifest["files"]["events.jsonl"]["sha256"]:
            raise PublicationError("Event file hash validation failed")

        if destination.exists():
            os.replace(destination, backup)
            moved_existing = True

        os.replace(staging, destination)

        if moved_existing:
            _remove_directory(backup)
        return destination
    except Exception:
        _remove_directory(staging)
        if moved_existing and backup.exists():
            if destination.exists():
                _remove_directory(destination)
            os.replace(backup, destination)
        raise
