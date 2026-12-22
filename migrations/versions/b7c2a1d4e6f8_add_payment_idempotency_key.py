"""add payment idempotency key

Revision ID: b7c2a1d4e6f8
Revises: 3e542594912b
Create Date: 2026-12-22 22:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7c2a1d4e6f8"
down_revision: str | Sequence[str] | None = "3e542594912b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add optional, globally unique payment creation idempotency keys."""
    op.add_column(
        "payments",
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
    )
    op.create_unique_constraint(
        "uq_payments_idempotency_key",
        "payments",
        ["idempotency_key"],
    )


def downgrade() -> None:
    """Remove payment creation idempotency keys."""
    op.drop_constraint(
        "uq_payments_idempotency_key",
        "payments",
        type_="unique",
    )
    op.drop_column("payments", "idempotency_key")
