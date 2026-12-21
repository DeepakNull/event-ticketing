import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedMixin, IdMixin, check_in


class PaymentStatus(StrEnum):
    created = "created"
    authorized = "authorized"
    captured = "captured"
    failed = "failed"
    refunded = "refunded"


class WebhookStatus(StrEnum):
    received = "received"
    processed = "processed"
    failed = "failed"


class RefundStatus(StrEnum):
    pending = "pending"
    processed = "processed"
    failed = "failed"


class Payment(Base, IdMixin, CreatedMixin):
    __tablename__ = "payments"

    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    gateway_payment_id: Mapped[str] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(20), default=PaymentStatus.created.value) 
    amount_paise: Mapped[int]
    method: Mapped[str | None] = mapped_column(String(30))
    raw: Mapped[dict] = mapped_column(JSONB, default=dict)

    __table_args__ = (
        check_in("status", PaymentStatus, "ck_payments_status"),
        CheckConstraint("amount_paise >= 0", name="ck_payments_amount"),
    )


class WebhookEvent(Base, IdMixin):
    __tablename__ = "webhook_events"

    provider: Mapped[str] = mapped_column(String(20))
    event_id: Mapped[str] = mapped_column(String(100))
    event_type: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), default=WebhookStatus.received.value)
    error: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("provider", "event_id", name="uq_webhook_provider_event"),
        check_in("status", WebhookStatus, "ck_webhook_events_status"),
    )


class Refund(Base, IdMixin, CreatedMixin):
    __tablename__ = "refunds"

    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"))
    gateway_refund_id: Mapped[str | None] = mapped_column(String(100))
    amount_paise: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default=RefundStatus.pending.value)
    reason: Mapped[str] = mapped_column(String(200), default="")
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        check_in("status", RefundStatus, "ck_refunds_status"),
        CheckConstraint("amount_paise >= 0", name="ck_refunds_amount"),
    )