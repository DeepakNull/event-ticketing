import uuid
from datetime import datetime

from pydantic import BaseModel


class Funnel(BaseModel):
    holds_created: int
    orders_created: int
    orders_paid: int
    hold_to_order_pct: float
    order_to_paid_pct: float


class SummaryOut(BaseModel):
    event_id: uuid.UUID
    capacity: int
    tickets_sold: int            # live tickets: valid + used
    sold_pct: float
    checked_in: int
    tickets_refunded: int
    gross_revenue_paise: int
    refunds_paise: int           # processed + pending
    refunds_pending_paise: int
    net_revenue_paise: int
    funnel: Funnel


class HourRow(BaseModel):
    hour: datetime
    orders: int
    tickets: int
    revenue_paise: int
    cumulative_revenue_paise: int
    cumulative_tickets: int
    revenue_change_paise: int | None   # null for the first hour
    revenue_rank: int


class SalesByHourOut(BaseModel):
    event_id: uuid.UUID
    tz: str
    hours: list[HourRow]


class CategoryRow(BaseModel):
    category_id: uuid.UUID
    name: str
    price_paise: int
    capacity: int
    tickets_sold: int
    revenue_paise: int
    sell_through_pct: float
    revenue_share_pct: float
    revenue_rank: int


class RevenueByCategoryOut(BaseModel):
    event_id: uuid.UUID
    total_revenue_paise: int
    categories: list[CategoryRow]


class AttendeeRow(BaseModel):
    ticket_id: uuid.UUID
    ticket_code: str
    status: str
    attendee_name: str
    attendee_email: str
    category_name: str
    seat_label: str
    purchased_at: datetime
    checked_in_at: datetime | None
    order_id: uuid.UUID


class AttendeePage(BaseModel):
    items: list[AttendeeRow]
    page: int
    page_size: int
    total: int