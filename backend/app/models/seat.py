import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, check_in


class SeatStatus(StrEnum):
    available = "available"
    held = "held"
    sold = "sold"


class Seat(Base, IdMixin):
    __tablename__ = "seats"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"))
    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("categories.id"), index=True)
    row_label: Mapped[str] = mapped_column(String(5))
    seat_number: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default=SeatStatus.available.value)
    hold_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("holds.id"), index=True)
    held_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("event_id", "row_label", "seat_number", name="uq_seats_event_row_number"),
        check_in("status", SeatStatus, "ck_seats_status"),
        Index("ix_seats_event_status", "event_id", "status"),
    )