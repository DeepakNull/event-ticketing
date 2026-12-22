import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedMixin, IdMixin, check_in


class HoldStatus(StrEnum):
    active = "active"
    converted = "converted"
    released = "released"
    expired = "expired"


class Hold(Base, IdMixin, CreatedMixin): 
    __tablename__ = "holds"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default=HoldStatus.active.value)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        check_in("status", HoldStatus, "ck_holds_status"),
        Index("ix_holds_status_expires_at", "status", "expires_at"),
    )