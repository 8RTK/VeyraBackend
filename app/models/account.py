from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String, Index, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        Index("uq_accounts_default_currency", "user_id", "currency", unique=True,
              postgresql_where=text("is_default")),
        CheckConstraint("balance >= 0", name="balance_nonnegative"),
        CheckConstraint("currency IN ('PLN', 'EUR', 'USD')", name="supported_currency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    currency: Mapped[str] = mapped_column(String(3))
    name: Mapped[str] = mapped_column(String(60), default="Rachunek", server_default="Rachunek")
    is_default: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    balance: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
