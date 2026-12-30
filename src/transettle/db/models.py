
import uuid

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from transettle.db.base import Base
from transettle.db.enums import EventProcessingStatus, PaymentEventType, PaymentStatus


class Payment(Base):
    __tablename__ = "payments"

    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_payments_idempotency_key",
        ),
        CheckConstraint(
            "amount_paise > 0",
            name="ck_payments_amount_positive",
        ),
        CheckConstraint(
            "length(currency) = 3",
            name="ck_payments_currency_length",
        ),
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    amount_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="INR",
    )

    payer_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    payee_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    idempotency_key: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        unique=True,
    )

    status: Mapped[PaymentStatus] = mapped_column(
        SAEnum(
            PaymentStatus,
            name="payment_status",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum: [item.value for item in enum],
        ),
        nullable=False,
        default=PaymentStatus.INITIATED,
    )

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class PaymentEvent(Base):
    __tablename__ = "payment_events"

    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_payment_events_idempotency_key",
        ),
        Index(
            "ix_payment_events_payment_timestamp",
            "payment_id",
            "event_timestamp",
        ),
        CheckConstraint(
            "processing_status IN ('applied', 'no_op', 'deferred', 'rejected')",
            name="ck_payment_events_processing_status",
        ),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("payments.payment_id", ondelete="RESTRICT"),
        nullable=False,
    )

    event_type: Mapped[PaymentEventType] = mapped_column(
        SAEnum(
            PaymentEventType,
            name="payment_event_type",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum: [item.value for item in enum],
        ),
        nullable=False,
    )

    event_timestamp: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    received_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    idempotency_key: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    payload: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
    )

    processing_status: Mapped[EventProcessingStatus] = mapped_column(
        SAEnum(
            EventProcessingStatus,
            name="event_processing_status",
            native_enum=False,
            create_constraint=False,
            values_callable=lambda enum: [item.value for item in enum],
        ),
        nullable=False,
        default=EventProcessingStatus.DEFERRED,
        server_default=EventProcessingStatus.DEFERRED.value,
    )

    processing_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )


class UserAccount(Base):
    __tablename__ = "user_accounts"

    __table_args__ = (
        UniqueConstraint("username", name="uq_user_accounts_username"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    username: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        nullable=False,
        default=True,
        server_default="true",
    )

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )