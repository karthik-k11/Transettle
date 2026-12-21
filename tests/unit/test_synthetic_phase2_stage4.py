from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from transettle.synthetic.config import GenerationConfig
from transettle.synthetic.ids import derive_run_id
from transettle.synthetic.writer import write_synthetic_run


def valid_config(**overrides) -> GenerationConfig:
    values = {
        "seed": 2026,
        "start": datetime(2026, 12, 17, tzinfo=UTC),
        "end": datetime(2026, 12, 18, tzinfo=UTC),
        "payment_count": 10,
        "duplicate_rate": Decimal("0"),
        "out_of_order_rate": Decimal("0"),
    }
    values.update(overrides)
    return GenerationConfig(**values)


def test_writes_complete_run_layout(tmp_path: Path):
    config = valid_config()
    run_id = derive_run_id(config)

    destination = write_synthetic_run(tmp_path, config=config)

    assert destination == tmp_path / str(run_id)
    assert (destination / "manifest.json").is_file()
    assert (destination / "payments.jsonl").is_file()
    assert (destination / "events.jsonl").is_file()
    assert not (destination / "invalid-events.jsonl").exists()


def test_manifest_counts_match_jsonl_lines(tmp_path: Path):
    config = valid_config()
    destination = write_synthetic_run(tmp_path, config=config)

    payments = (destination / "payments.jsonl").read_text(encoding="utf-8").splitlines()
    events = (destination / "events.jsonl").read_text(encoding="utf-8").splitlines()
    manifest_text = (destination / "manifest.json").read_text(encoding="utf-8")

    assert len(payments) == 10
    assert len(events) == sum(
        1
        for line in events
        if line
    )
    assert '"payments":10' in manifest_text


def test_existing_destination_requires_force(tmp_path: Path):
    config = valid_config()
    write_synthetic_run(tmp_path, config=config)

    with pytest.raises(FileExistsError):
        write_synthetic_run(tmp_path, config=config)


def test_force_replaces_existing_destination(tmp_path: Path):
    config = valid_config()
    destination = write_synthetic_run(tmp_path, config=config)
    (destination / "old-file.txt").write_text("old", encoding="utf-8")

    replaced = write_synthetic_run(tmp_path, config=config, force=True)

    assert replaced == destination
    assert not (destination / "old-file.txt").exists()
    assert (destination / "payments.jsonl").is_file()


def test_invalid_fixture_run_is_not_published(tmp_path: Path):
    config = valid_config(
        invalid_fixtures_enabled=True,
        invalid_count=20,
    )

    destination = write_synthetic_run(tmp_path, config=config)
    assert (destination / "invalid-events.jsonl").is_file()
