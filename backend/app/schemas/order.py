import uuid
from datetime import datetime

from pydantic import BaseModel


class VerifyPaymentIn(BaseModel):
    # the exact three fields Razorpay's checkout hands back to the browser
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class CheckoutOut(BaseModel):
    order_id: uuid.UUID
    status: str
    requires_payment: bool           # false for free events (already paid)
    gateway_order_id: str | None
    amount_paise: int
    currency: str
    key_id: str | None               # public Razorpay key for the checkout modal
    hold_expires_at: datetime | None


class EventBrief(BaseModel):
    id: uuid.UUID
    title: str
    venue: str
    starts_at: datetime


class OrderItemOut(BaseModel):
    seat_id: uuid.UUID
    category_name: str
    row_label: str
    seat_number: int
    price_paise: int


class TicketOut(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    seat_id: uuid.UUID
    category_name: str
    row_label: str
    seat_number: int


class OrderOut(BaseModel):
    id: uuid.UUID
    status: str
    amount_paise: int
    currency: str
    gateway_order_id: str | None
    created_at: datetime
    paid_at: datetime | None
    event: EventBrief
    items: list[OrderItemOut]
    tickets: list[TicketOut]


class OrderSummary(BaseModel):
    id: uuid.UUID
    status: str
    amount_paise: int
    currency: str
    event_id: uuid.UUID
    event_title: str
    created_at: datetime
    paid_at: datetime | None
    ticket_count: int