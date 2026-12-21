import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedMixin, IdMixin, check_in


class OrderStatus(StrEnum):
    pending = "pending"
    paid = "paid"
    expired = "expired"
    failed_seats_lost = "failed_seats_lost"
    refund_pending = "refund_pending"
    refunded = "refunded"


class Order(Base, IdMixin, CreatedMixin):
    __tablename__ = "orders"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"))
    hold_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("holds.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default=OrderStatus.pending.value)
    amount_paise: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    idempotency_key: Mapped[str] = mapped_column(String(100))
    gateway_order_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_orders_user_idempotency"),  
        CheckConstraint("amount_paise >= 0", name="ck_orders_amount"),
        check_in("status", OrderStatus, "ck_orders_status"),
        Index("ix_orders_event_status_paid_at", "event_id", "status", "paid_at"),
    )


class OrderItem(Base, IdMixin):
    __tablename__ = "order_items"

    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    seat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("seats.id"))
    price_paise: Mapped[int]  # snapshot of the price at purchase time

    __table_args__ = (
        UniqueConstraint("order_id", "seat_id", name="uq_order_items_order_seat"),
        CheckConstraint("price_paise >= 0", name="ck_order_items_price"),
    )