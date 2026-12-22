import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.order import EventBrief


# ---------- my tickets ----------
class TicketDetail(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    event_id: uuid.UUID
    code: str                 # the human-typable fallback, e.g. K7QD-2MXA-9PTR
    status: str               # valid | used | refunded
    seat_id: uuid.UUID
    seat_label: str           # "A5"
    row_label: str
    seat_number: int
    category_name: str
    qr_token: str
    issued_at: datetime
    used_at: datetime | None


class TicketWithEvent(TicketDetail):
    event: EventBrief


class EventTickets(BaseModel):
    event: EventBrief
    tickets: list[TicketDetail]


# ---------- check-in ----------
class CheckInIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    token: str | None = Field(default=None, max_length=200)
    ticket_code: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _exactly_one(self):
        if bool(self.token) == bool(self.ticket_code):
            raise ValueError("Send exactly one of token or ticket_code")
        return self


class CheckInTicket(BaseModel):
    id: uuid.UUID
    code: str
    seat_label: str
    category_name: str
    attendee_name: str        # for the gate: "Is this you?" (no email, no phone)


class CheckInOut(BaseModel):
    result: Literal["VALID", "ALREADY_USED", "REFUNDED", "INVALID_TOKEN", "WRONG_EVENT"]
    message: str
    ticket: CheckInTicket | None = None
    used_at: datetime | None = None


class CheckInStats(BaseModel):
    event_id: uuid.UUID
    sold: int          # valid + used (live tickets)
    checked_in: int    # used
    remaining: int     # valid
    refunded: int