import uuid
from datetime import datetime

from pydantic import BaseModel, field_validator

from app.core.config import get_settings


class HoldCreate(BaseModel):
    seat_ids: list[uuid.UUID]

    @field_validator("seat_ids")
    @classmethod 
    def _check(cls, v: list[uuid.UUID]) -> list[uuid.UUID]:
        max_seats = get_settings().max_seats_per_hold
        if not 1 <= len(v) <= max_seats:
            raise ValueError(f"Choose between 1 and {max_seats} seats")
        if len(set(v)) != len(v):
            raise ValueError("Duplicate seats in request")
        return v


class HoldSeatOut(BaseModel):
    id: uuid.UUID
    category_id: uuid.UUID
    category_name: str
    row_label: str
    seat_number: int
    price_paise: int


class HoldOut(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    status: str
    expires_at: datetime
    seconds_left: int
    total_paise: int
    seats: list[HoldSeatOut]