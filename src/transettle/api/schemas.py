from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from transettle.db.enums import PaymentStatus


class PaymentCreate(BaseModel):
    amount_paise: int = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    payer_id: str = Field(min_length=1, max_length=64)
    payee_id: str = Field(min_length=1, max_length=64)


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    payment_id: UUID
    amount_paise: int
    currency: str
    payer_id: str
    payee_id: str
    status: PaymentStatus
    created_at: datetime
    updated_at: datetime
