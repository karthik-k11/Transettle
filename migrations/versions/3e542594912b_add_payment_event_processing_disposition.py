"""add payment event processing disposition

Revision ID: 3e542594912b
Revises: f0d4719fa343
Create Date: 2026-12-16 21:17:33.972402

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '3e542594912b'
down_revision: str | Sequence[str] | None = 'f0d4719fa343'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "payment_events",
        sa.Column(
            "processing_status",
            sa.Enum(
                "applied",
                "no_op",
                "deferred",
                "rejected",
                name="event_processing_status",
                native_enum=False,
                create_constraint=False,
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "payment_events",
        sa.Column("processing_reason", sa.Text(), nullable=True),
    )

    op.execute(
        sa.text(
            """
            UPDATE payment_events
            SET processing_status = 'deferred',
                processing_reason = 'Pre-lifecycle event requires reconciliation'
            WHERE processing_status IS NULL
            """
        )
    )
    op.create_check_constraint(
        "ck_payment_events_processing_status",
        "payment_events",
        "processing_status IN ('applied', 'no_op', 'deferred', 'rejected')",
    )
    op.alter_column(
        "payment_events",
        "processing_status",
        existing_type=sa.Enum(
            "applied",
            "no_op",
            "deferred",
            "rejected",
            name="event_processing_status",
            native_enum=False,
            create_constraint=False,
        ),
        nullable=False,
        server_default="deferred",
    )


def downgrade() -> None:
    """Prevent downgrades that would discard event processing history."""
    raise RuntimeError(
        "This migration is intentionally irreversible because removing "
        "processing_status would discard payment-event dispositions."
    )
