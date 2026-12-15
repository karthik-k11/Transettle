from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from transettle.api.schemas import PaymentCreate, PaymentRead
from transettle.db.enums import PaymentStatus
from transettle.db.models import Payment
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
