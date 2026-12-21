import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedMixin, IdMixin, check_in


class TicketStatus(StrEnum):
    valid = "valid"
    used = "used"
    refunded = "refunded"


class Ticket(Base, IdMixin, CreatedMixin):
    __tablename__ = "tickets"

    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"), index=True)
    seat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("seats.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    status: Mapped[str] = mapped_column(String(20), default=TicketStatus.valid.value)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_in_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))

    __table_args__ = (
        check_in("status", TicketStatus, "ck_tickets_status"),
        # THE oversell backstop: a seat can have at most one live ticket
        Index(
            "uq_tickets_one_live_ticket_per_seat",
            "seat_id",
            unique=True,
            postgresql_where=text("status IN ('valid', 'used')"),
        ),
        Index("ix_tickets_event_status", "event_id", "status"),
    )