from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    Response,
    status,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from transettle.api.dependencies import require_authenticated_user
from transettle.api.schemas import (
    PaymentCreate,
    PaymentEventCreate,
    PaymentEventRead,
    PaymentRead,
    PaymentReconciliationRead,
    SystemReconciliationRead,
)
from transettle.db.enums import (
    EventProcessingStatus,
    PaymentEventType,
    PaymentStatus,
)
from transettle.db.models import Payment, PaymentEvent
from transettle.db.session import get_db_session
from transettle.services.payment_lifecycle import (
    IdempotencyConflictError,
    PaymentNotFoundError,
    ingest_payment_event,
)
from transettle.services.payment_reconciliation import (
    PaymentNotFoundError as ReconciliationPaymentNotFoundError,
)
from transettle.services.payment_reconciliation import (
    summarize_payment_reconciliation,
)
from transettle.services.system_reconciliation import (
    summarize_system_reconciliation,
)

router = APIRouter(
    prefix="/payments",
    tags=["Payments"],
    dependencies=[Depends(require_authenticated_user)],
)


@router.get(
    "/reconciliation/summary",
    response_model=SystemReconciliationRead,
)
def get_system_reconciliation(
    db: Annotated[Session, Depends(get_db_session)],
) -> SystemReconciliationRead:
    summary = summarize_system_reconciliation(db)
    return SystemReconciliationRead.model_validate(summary)


@router.post(
    "",
    response_model=PaymentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_payment(
    payment_data: PaymentCreate,
    response: Response,
    db: Annotated[Session, Depends(get_db_session)],
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", min_length=1, max_length=128),
    ] = None,
) -> Payment:
    if idempotency_key is not None:
        existing = db.scalar(
            select(Payment).where(Payment.idempotency_key == idempotency_key)
        )
        if existing is not None:
            if (
                existing.amount_paise != payment_data.amount_paise
                or existing.currency != payment_data.currency
                or existing.payer_id != payment_data.payer_id
                or existing.payee_id != payment_data.payee_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key was already used for a different payment.",
                )
            response.status_code = status.HTTP_200_OK
            return existing

    payment = Payment(
        amount_paise=payment_data.amount_paise,
        currency=payment_data.currency,
        payer_id=payment_data.payer_id,
        payee_id=payment_data.payee_id,
        status=PaymentStatus.INITIATED,
        idempotency_key=idempotency_key,
    )
    db.add(payment)
    db.flush()
    initial_event = PaymentEvent(
        payment_id=payment.payment_id,
        event_type=PaymentEventType.PAYMENT_INITIATED,
        event_timestamp=datetime.now(UTC),
        source="transettle.api",
        idempotency_key=f"payment-created:{payment.payment_id}",
        payload={},
        processing_status=EventProcessingStatus.APPLIED,
    )
    db.add(initial_event)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if idempotency_key is None:
            raise
        existing = db.scalar(
            select(Payment).where(Payment.idempotency_key == idempotency_key)
        )
        if existing is None:
            raise
        if (
            existing.amount_paise != payment_data.amount_paise
            or existing.currency != payment_data.currency
            or existing.payer_id != payment_data.payer_id
            or existing.payee_id != payment_data.payee_id
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency key was already used for a different payment.",
            ) from None
        response.status_code = status.HTTP_200_OK
        return existing
    db.refresh(payment)
    return payment


@router.get("/{payment_id}", response_model=PaymentRead)
def get_payment(
    payment_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
) -> Payment:
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )
    return payment


@router.get(
    "/{payment_id}/reconciliation",
    response_model=PaymentReconciliationRead,
)
def get_payment_reconciliation(
    payment_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
) -> PaymentReconciliationRead:
    try:
        summary = summarize_payment_reconciliation(
            db,
            payment_id=payment_id,
        )
    except ReconciliationPaymentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        ) from None
    return PaymentReconciliationRead.model_validate(summary)


@router.post(
    "/{payment_id}/events",
    response_model=PaymentEventRead,
    status_code=status.HTTP_201_CREATED,
)
def create_payment_event(
    payment_id: UUID,
    event_data: PaymentEventCreate,
    response: Response,
    db: Annotated[Session, Depends(get_db_session)],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=128),
    ],
) -> PaymentEvent:
    try:
        result = ingest_payment_event(
            db,
            payment_id=payment_id,
            event_type=event_data.event_type,
            event_timestamp=event_data.event_timestamp,
            source=event_data.source,
            idempotency_key=idempotency_key,
            payload=event_data.payload,
        )
    except PaymentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        ) from None
    except IdempotencyConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from None

    if not result.inserted:
        response.status_code = status.HTTP_200_OK
    elif result.event.processing_status == EventProcessingStatus.DEFERRED:
        response.status_code = status.HTTP_202_ACCEPTED
    return result.event


@router.get(
    "/{payment_id}/events",
    response_model=list[PaymentEventRead],
)
def list_payment_events(
    payment_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[PaymentEvent]:
    if db.get(Payment, payment_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    statement = (
        select(PaymentEvent)
        .where(PaymentEvent.payment_id == payment_id)
        .order_by(PaymentEvent.event_timestamp, PaymentEvent.event_id)
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())
