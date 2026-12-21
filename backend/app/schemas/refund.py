import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RefundIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str | None = Field(default=None, max_length=200)


class RefundOut(BaseModel):
    order_id: uuid.UUID
    order_status: str          # refund_pending | refunded | failed_seats_lost | paid (after a failed refund)
    refund_id: uuid.UUID | None
    refund_status: str         # pending | processed | failed
    amount_paise: int
    reason: str
    processed_at: datetime | None