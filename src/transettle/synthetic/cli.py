import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from transettle.synthetic.config import (
    GenerationConfig,
    InvalidFixtureDistribution,
    ScenarioDistribution,
)
from transettle.synthetic.writer import PublicationError, write_synthetic_run


def _timezone_aware_iso(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "timestamp must be a valid ISO 8601 value"
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError(
            "timestamp must include a timezone"
        )
    return parsed


def _decimal_rate(value: str) -> Decimal:
    try:
        rate = Decimal(value)
    except Exception as error:
        raise argparse.ArgumentTypeError("rate must be a decimal") from error
    if not rate.is_finite() or rate < 0 or rate > 1:
        raise argparse.ArgumentTypeError("rate must be between 0 and 1")
    return rate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="transettle-synthetic",
        description="Generate deterministic Transettle synthetic payment data.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate = subparsers.add_parser(
        "generate",
        help="Generate a complete synthetic run.",
    )
    generate.add_argument("--seed", type=int, required=True)
    generate.add_argument("--start", type=_timezone_aware_iso, required=True)
    generate.add_argument("--end", type=_timezone_aware_iso, required=True)
    generate.add_argument("--count", type=int, default=100)
    generate.add_argument("--duplicate-rate", type=_decimal_rate, default=Decimal("0.05"))
    generate.add_argument(
        "--out-of-order-rate",
        type=_decimal_rate,
        default=Decimal("0.05"),
    )
    generate.add_argument(
        "--invalid-fixtures",
        action="store_true",
        help="Include lifecycle, idempotency, and schema-invalid fixtures.",
    )
    generate.add_argument("--invalid-count", type=int, default=20)
    generate.add_argument("--output", type=Path, default=Path("data/synthetic"))
    generate.add_argument("--force", action="store_true")
    return parser


def _build_config(args: argparse.Namespace) -> GenerationConfig:
    if args.count < 1:
        raise ValueError("payment count must be positive")
    if args.invalid_count < 0:
        raise ValueError("invalid count must not be negative")

    invalid_distribution = InvalidFixtureDistribution()
    if not args.invalid_fixtures:
        invalid_distribution = InvalidFixtureDistribution(
            lifecycle_rejected=0,
            idempotency_conflict=0,
            schema_validation_failure=0,
        )

    return GenerationConfig(
        seed=args.seed,
        start=args.start,
        end=args.end,
        payment_count=args.count,
        scenario_distribution=ScenarioDistribution(),
        duplicate_rate=args.duplicate_rate,
        out_of_order_rate=args.out_of_order_rate,
        invalid_fixtures_enabled=args.invalid_fixtures,
        invalid_count=args.invalid_count,
        invalid_distribution=invalid_distribution,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = _build_config(args)
        destination = write_synthetic_run(
            args.output,
            config=config,
            force=args.force,
        )
    except FileExistsError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (PublicationError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 3

    print(f"published synthetic run: {destination}")
    return 0
