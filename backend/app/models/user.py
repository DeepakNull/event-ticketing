import enum
from sqlalchemy import Enum, String
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, CreatedMixin, IdMixin, check_in


class UserRole(str, enum.Enum):
    attendee = "attendee"
    organizer = "organizer"
    
    
class User(Base, IdMixin, CreatedMixin):
    __tablename__ = "users"
    
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20), default=UserRole.attendee.value)

    __table_args__ = (check_in("role", UserRole, "ck_users_role"),)