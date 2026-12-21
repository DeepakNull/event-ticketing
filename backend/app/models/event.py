import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedMixin, IdMixin, check_in


class EventStatus(StrEnum):
    draft = "draft"
    published = "published"


class Event(Base, IdMixin, CreatedMixin):
    __tablename__ = "events"

    organizer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True) 
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    venue: Mapped[str] = mapped_column(String(200))
    banner_url: Mapped[str | None] = mapped_column(String(500))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default=EventStatus.draft.value)

    __table_args__ = (
        check_in("status", EventStatus, "ck_events_status"),
        Index("ix_events_status_starts_at", "status", "starts_at"),
    )


class Category(Base, IdMixin):
    __tablename__ = "categories"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"), index=True)
    name: Mapped[str] = mapped_column(String(50))
    price_paise: Mapped[int]
    rows: Mapped[int]
    seats_per_row: Mapped[int]
    sort_order: Mapped[int] = mapped_column(default=0)

    __table_args__ = (
        UniqueConstraint("event_id", "name", name="uq_categories_event_name"),
        CheckConstraint("price_paise >= 0", name="ck_categories_price"),
        CheckConstraint("rows > 0 AND seats_per_row > 0", name="ck_categories_dims"),
    )