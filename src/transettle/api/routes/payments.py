from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from transettle.api.schemas import (
    PaymentCreate,
    PaymentEventCreate,
    PaymentEventRead,
    PaymentRead,
)
from transettle.db.enums import PaymentStatus
from transettle.db.models import Payment, PaymentEvent
from transettle.db.session import get_db_session

router = APIRouter(prefix="/payments", tags=["Payments"])


@router.post(
    "",
    response_model=PaymentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_payment(
    payment_data: PaymentCreate,
    db: Annotated[Session, Depends(get_db_session)],
) -> Payment:
    payment = Payment(
        amount_paise=payment_data.amount_paise,
        currency=payment_data.currency,
        payer_id=payment_data.payer_id,
        payee_id=payment_data.payee_id,
        status=PaymentStatus.INITIATED,
    )
    db.add(payment)
    db.commit()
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


def _event_matches_request(
    event: PaymentEvent,
    payment_id: UUID,
    event_data: PaymentEventCreate,
) -> bool:
    return (
        event.payment_id == payment_id
        and event.event_type == event_data.event_type
        and event.event_timestamp == event_data.event_timestamp
        and event.source == event_data.source
        and event.payload == event_data.payload
    )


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
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    existing_event = db.scalar(
        select(PaymentEvent).where(PaymentEvent.idempotency_key == idempotency_key)
    )
    if existing_event is not None:
        if not _event_matches_request(existing_event, payment_id, event_data):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency key was already used for a different event",
            ) from None
        response.status_code = status.HTTP_200_OK
        return existing_event

    event = PaymentEvent(
        payment_id=payment_id,
        event_type=event_data.event_type,
        event_timestamp=event_data.event_timestamp,
        source=event_data.source,
        idempotency_key=idempotency_key,
        payload=event_data.payload,
    )
    db.add(event)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing_event = db.scalar(
            select(PaymentEvent).where(PaymentEvent.idempotency_key == idempotency_key)
        )
        if existing_event is None:
            raise
        if not _event_matches_request(existing_event, payment_id, event_data):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency key was already used for a different event",
            ) from None
        response.status_code = status.HTTP_200_OK
        return existing_event

    db.refresh(event)
    return event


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
